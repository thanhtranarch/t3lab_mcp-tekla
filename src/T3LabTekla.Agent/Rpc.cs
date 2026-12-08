using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Threading;

namespace T3LabTekla.Agent
{
    /// <summary>Handles one request line from the bridge. Methods: health, tools/list, tools/call. Wire protocol 1 (Auth.cs).</summary>
    internal static class Rpc
    {
        public static string Handle(string line)
        {
            Dictionary<string, object> request;
            try { request = Json.Parse(line) as Dictionary<string, object>; }
            catch { return null; }
            if (request == null || !request.ContainsKey("method")) return null;

            request.TryGetValue("id", out object id);
            string method = Convert.ToString(request["method"]);
            request.TryGetValue("params", out object rawParams);
            // wire protocol 1: the token on every line; health answers a short record without it, the rest is refused
            request.TryGetValue("auth", out object auth);
            bool authorized = Auth.Check(auth);
            var p = new Args(rawParams);
            try
            {
                object result;
                switch (method)
                {
                    case "health": result = authorized ? Health() : ShortHealth(); break;
                    case "tools/list":
                        if (!authorized) return Unauthorized(id);
                        result = Registry.ListJson();
                        break;
                    case "tools/call":
                        if (!authorized) return Unauthorized(id);
                        result = CallTool(p.ReqStr("name"), new Args(p.Raw("arguments")), ClientKey(p.Raw("client")),
                            p.Str("lane"), p.Num("queue_wait_s", 0), p.Num("sent_at", 0));
                        break;
                    default: return Error(id, -32601, "unknown_method", "Unknown method: " + method);
                }
                return Json.Write(new Dictionary<string, object> { ["id"] = id, ["result"] = result });
            }
            catch (Exception ex)
            {
                Log.Error(method + ": " + ex);
                return Error(id, -32603, "internal_error", ex.Message);
            }
        }

        static string Error(object id, int code, string errorCode, string message) =>
            Json.Write(new Dictionary<string, object>
            {
                ["id"] = id,
                ["error"] = new Dictionary<string, object> { ["code"] = code, ["error_code"] = errorCode, ["message"] = message },
            });

        static string Unauthorized(object id) =>
            Error(id, Auth.UnauthorizedCode, "unauthorized",
                "The T3Lab Tekla agent needs its auth token (%APPDATA%\\T3LabTekla\\auth_token) on every request. Nothing was run.");

        /// <summary>The queue key of a bridge: app name + bridge process, so two chats of one app are two agents.</summary>
        static string ClientKey(object raw)
        {
            if (!(raw is Dictionary<string, object> d)) return "ai";
            string name = d.TryGetValue("name", out object n) ? Convert.ToString(n) : "";
            string session = d.TryGetValue("session", out object s) ? Convert.ToString(s) : "";
            name = string.IsNullOrWhiteSpace(name) ? "ai" : name.Trim();
            return string.IsNullOrEmpty(session) ? name : name + "#" + session;
        }

        /// <summary>"claude-ai#1234" -> "Claude" (the words the T3Lab bars use).</summary>
        internal static string Label(string key)
        {
            string name = (key ?? "ai").Split('#')[0].ToLowerInvariant();
            if (name.Contains("claude-code") || name == "claude code") return "Claude Code";
            if (name.Contains("claude")) return "Claude";
            if (name.Contains("cursor")) return "Cursor";
            if (name.Contains("codex") || name.Contains("openai") || name.Contains("chatgpt")) return "Codex";
            if (name.Contains("copilot") || name.Contains("vscode") || name.Contains("visual studio code")) return "Copilot";
            if (name.Contains("gemini")) return "Gemini";
            if (name.Contains("antigravity")) return "Antigravity";
            if (name.Contains("windsurf")) return "Windsurf";
            string raw = (key ?? "ai").Split('#')[0];
            return raw.Length > 24 ? raw.Substring(0, 24) : raw;
        }

        /// <summary>Answered on the socket thread, never waits for Tekla, so the bridge can probe a busy agent.</summary>
        static object Health()
        {
            var q = Entry.Queue.Status();
            if (q.TryGetValue("agent", out object a)) q["agent"] = Label(a as string);
            if (q.TryGetValue("waiting_agents", out object w) && w is List<object> list)
                q["waiting_agents"] = list.Select(x => (object)Label(x as string)).Distinct().ToList();
            return new Dictionary<string, object>
            {
                ["app"] = "T3LabTekla",
                ["version"] = Entry.Version,
                ["pid"] = Process.GetCurrentProcess().Id,
                ["port"] = Entry.Port,
                ["protocol"] = Auth.Protocol,
                ["auth_required"] = true,
                ["authorized"] = true,
                ["tekla"] = Entry.TeklaVersion,
                ["build"] = Entry.BuildFor,
                ["model"] = Entry.ModelName,
                ["connected"] = Entry.Connected,
                ["paused"] = Paused,
                ["calls"] = Interlocked.Read(ref Entry.CallCount),
                ["queue"] = q,
                // optional features: "dry_run" = review before apply on the tools listed here (docs/review-before-apply.md)
                ["capabilities"] = new List<object> { Preview.Capability },
                ["preview"] = new Dictionary<string, object>
                {
                    ["token_ttl_s"] = (int)Preview.Tokens.Ttl.TotalSeconds,
                    ["fidelity"] = Preview.Fidelity,
                    ["tools"] = Registry.PreviewTools.Cast<object>().ToList(),
                },
            };
        }

        /// <summary>health without the token: enough to find the agent and see that it wants one, nothing about the model.</summary>
        static object ShortHealth() => new Dictionary<string, object>
        {
            ["app"] = "T3LabTekla",
            ["version"] = Entry.Version,
            ["pid"] = Process.GetCurrentProcess().Id,
            ["port"] = Entry.Port,
            ["protocol"] = Auth.Protocol,
            ["auth_required"] = true,
            ["authorized"] = false,
        };

        /// <summary>Pause on the T3Lab Agent Bar: Tekla has no bar of its own, so a file says "no AI changes".</summary>
        internal static bool Paused => File.Exists(Path.Combine(Log.DataDir, "paused"));

        const int DefaultQueueWaitMs = 60000, MaxQueueWaitMs = 30 * 60 * 1000;

        /// <summary>
        /// Edits a failed Write tool made before its error, which Tekla keeps pending [ASSUMPTION: Harness C.2 A3, the Open API
        /// has no way to discard them] and the next Model.CommitChanges() would commit with another call's change. They are
        /// committed at once instead (one undo step of their own, reported as partial_write). When even that commit fails, this
        /// is set and the next Write tool commits them on their own first, or refuses (pending_edits).
        /// </summary>
        static bool _pendingAfterError;

        static object CallTool(string name, Args args, string client, string lane, double queueWaitS, double sentAt)
        {
            ToolDef def = Registry.Get(name);
            if (def == null) return ErrorResult($"Unknown tool '{name}'. Call tools/list (or get_status) to see the tools.");
            object unsupported = PreviewUnsupported(def, args);
            if (unsupported != null) return unsupported;
            // review before apply: dry_run wins over preview_token (the token is then not used up)
            bool dryRun = def.Preview && IsDryRun(args);
            string token = def.Preview && !dryRun ? args.Str(Preview.PreviewTokenArg) : null;
            if (string.IsNullOrWhiteSpace(token)) token = null;
            Interlocked.Increment(ref Entry.CallCount);
            var sw = Stopwatch.StartNew();
            string outcome = dryRun ? "dry run" : token != null ? "applied preview" : "ok";
            int deadlineMs = queueWaitS > 0 ? (int)Math.Min(queueWaitS * 1000, MaxQueueWaitMs) : DefaultQueueWaitMs;
            if (sentAt > 0)   // the bridge's clock: time on the wire counts against the deadline too
            {
                double onWire = (DateTime.UtcNow - new DateTime(1970, 1, 1, 0, 0, 0, DateTimeKind.Utc)).TotalSeconds - sentAt;
                if (onWire > 0 && onWire < 3600) deadlineMs = Math.Max(1, deadlineMs - (int)(onWire * 1000));
            }
            try
            {
                // a preview changes nothing, so it is allowed while the user paused AI changes
                if (def.Kind == ToolKind.Write && Paused && !dryRun)
                {
                    outcome = "paused";
                    return Coded("paused_by_user", "The user paused AI changes in Tekla Structures (T3Lab Agent Bar). Nothing was changed.",
                        true, "Do read-only work meanwhile, or ask the user to press Resume Tekla on the T3Lab Agent Bar.");
                }
                if (def.Background) return Success(def.Handler(null, args));
                using (Entry.Queue.Enter(client, name, lane, deadlineMs))
                {
                    var model = Entry.RequireModel();
                    string note = null;
                    if (def.Kind == ToolKind.Write && !dryRun && _pendingAfterError)
                    {
                        if (!TryCommit(model))
                        {
                            outcome = "pending edits";
                            return Coded("pending_edits",
                                "Edits left by an earlier failed call could not be committed in Tekla Structures, so this change was not run (it would be " +
                                "committed together with them). Nothing was run.", false,
                                "Ask the user to check the model in Tekla (undo or keep the last edits, save), then retry.");
                        }
                        _pendingAfterError = false;
                        note = "Edits left by an earlier failed call were committed first, as their own undo step.";
                        Log.Info("committed the edits left by a failed call on their own");
                    }
                    Tk.Writes = 0;
                    object value;
                    try
                    {
                        if (dryRun)
                        {
                            value = Preview.DryRun(model, def, args);
                            if (Tk.Writes > 0) throw new InvalidOperationException("the dry run of " + name + " edited the model (a bug in its planner)");
                        }
                        else if (token != null) value = Preview.Apply(model, def, args, token);   // commits itself
                        else
                        {
                            value = def.Handler(model, args);
                            if (def.Kind == ToolKind.Write) Preview.Commit(model, Preview.UndoName(def));
                        }
                    }
                    catch (Exception ex) when (def.Kind == ToolKind.Write && Tk.Writes > 0)
                    {
                        throw PartialWrite(model, def, ex);
                    }
                    if (note != null && value is Dictionary<string, object> d && !d.ContainsKey("note")) d["note"] = note;
                    return Success(value);
                }
            }
            catch (Conductor.BusyException be)
            {
                outcome = "busy: " + be.Message;
                return BusyResult(be, deadlineMs / 1000.0);
            }
            catch (StalePreviewException sp)
            {
                outcome = "stale preview: " + PreviewTokens.Reason(sp.Why);
                return Coded("stale_preview", sp.Message, true,
                    "Call the tool again with dry_run=true, show the new changes, then apply with the new preview_token.",
                    extra: new Dictionary<string, object> { ["reason"] = PreviewTokens.Reason(sp.Why) });
            }
            catch (PartialWriteException pw)
            {
                outcome = "partial write: " + pw.Message;
                return Coded("partial_write", pw.Message, false,
                    pw.Committed
                        ? "Check the objects (get_object_info) and undo the last step in Tekla if they should not stay; then retry."
                        : "Ask the user to check the model in Tekla: the next change commits these edits on its own first.",
                    nothingRan: false,
                    extra: new Dictionary<string, object> { ["committed"] = pw.Committed, ["edits"] = pw.Edits, ["undo_name"] = Preview.UndoName(def) + " (failed part way)" });
            }
            catch (ToolError te)
            {
                outcome = "error: " + te.Message;
                return ErrorResult(te.Message);
            }
            catch (Exception ex)
            {
                outcome = "exception: " + ex.GetType().Name;
                Log.Error(name + ": " + ex);
                return ErrorResult($"{ex.GetType().Name}: {ex.Message}");
            }
            finally
            {
                Log.Info($"{name} {sw.ElapsedMilliseconds}ms {outcome}");
            }
        }

        sealed class PartialWriteException : Exception
        {
            public readonly bool Committed;
            public readonly int Edits;

            public PartialWriteException(string message, bool committed, int edits) : base(message)
            {
                Committed = committed;
                Edits = edits;
            }
        }

        static bool TryCommit(Tekla.Structures.Model.Model model, string message = "T3Lab: edits of a failed call")
        {
            try { return Preview.Commit(model, message); }
            catch (Exception ex)
            {
                Log.Error("commit after error: " + ex);
                return false;
            }
        }

        /// <summary>A Write tool failed after it edited the model: commit those edits now, never with a later call.</summary>
        static PartialWriteException PartialWrite(Tekla.Structures.Model.Model model, ToolDef def, Exception ex)
        {
            int edits = Tk.Writes;
            bool committed = TryCommit(model, Preview.UndoName(def) + " (failed part way)");
            if (!committed) _pendingAfterError = true;
            Log.Error($"{def.Name} failed after {edits} edit(s), committed: {committed}: {ex}");
            string why = ex is ToolError ? ex.Message : $"{ex.GetType().Name}: {ex.Message}";
            return new PartialWriteException(
                $"{def.Name} failed part way: {why} " + (committed
                    ? "The edits Tekla made before the error were committed now, as one undo step, so they cannot join a later change."
                    : "The edits Tekla made before the error could not be committed; the next change commits them on its own first."),
                committed, edits);
        }

        /// <summary>dry_run=true on a call; a value that is not true / false counts as a dry run (never write by mistake).</summary>
        static bool IsDryRun(Args args)
        {
            try { return args.Bool(Preview.DryRunArg, false); }
            catch (ToolError) { return true; }
        }

        /// <summary>
        /// dry_run / preview_token sent to a write tool that has no review before apply (or not for these arguments): refused
        /// before anything runs, so a client that meant "preview" never changes the model by mistake. Read tools ignore them.
        /// </summary>
        static object PreviewUnsupported(ToolDef def, Args args)
        {
            if (def.Kind == ToolKind.Read) return null;
            bool dry = IsDryRun(args);
            bool token = args.Has(Preview.PreviewTokenArg) && !string.IsNullOrWhiteSpace(args.Str(Preview.PreviewTokenArg));
            if (!dry && !token) return null;
            string arg = dry ? "dry_run" : "preview_token";
            string why = !def.Preview ? $"{def.Name} has no review before apply ({arg} is not one of its arguments)." : def.NoPreview?.Invoke(args);
            if (why == null) return null;
            return Coded("dry_run_unsupported", why + " Nothing was run.", false,
                "Call it without dry_run / preview_token after the user agreed to the change.");
        }

        static object BusyResult(Conductor.BusyException be, double waitedS)
        {
            string who = be.Agent == null ? null : Label(be.Agent);
            string message = be.Agent == null
                ? $"Tekla Structures did not get to this call within {waitedS:0} s. Nothing was run."
                : $"Tekla Structures is busy with another AI call ({be.Tool} for {who}, {be.RunningS:0} s so far). Nothing was run.";
            var body = new Dictionary<string, object>
            {
                ["error_code"] = "tekla_busy",
                ["message"] = message,
                ["retryable"] = true,
                ["nothing_ran"] = true,
                ["hint"] = "Do other work (read-only tools of other apps, planning) and retry after retry_after_s.",
                ["retry_after_s"] = Math.Max(5, Math.Min(60, (int)Math.Ceiling(be.RunningS > 0 ? be.RunningS : 10))),
                ["ahead"] = be.Ahead,
            };
            if (be.Agent != null)
                body["running"] = new Dictionary<string, object> { ["agent"] = who, ["tool"] = be.Tool, ["running_s"] = be.RunningS };
            return Text(Json.Write(body), true);
        }

        static object Coded(string code, string message, bool retryable, string hint, bool nothingRan = true,
            Dictionary<string, object> extra = null)
        {
            var body = new Dictionary<string, object>
            {
                ["error_code"] = code, ["message"] = message, ["retryable"] = retryable, ["nothing_ran"] = nothingRan, ["hint"] = hint,
            };
            if (extra != null)
                foreach (var kv in extra) body[kv.Key] = kv.Value;
            return Text(Json.Write(body), true);
        }

        static object Success(object value) => Text(value is string s ? s : Json.Write(value), false);

        static object ErrorResult(string message) => Text(message, true);

        static object Text(string text, bool isError)
        {
            var result = new Dictionary<string, object>
            {
                ["content"] = new List<object> { new Dictionary<string, object> { ["type"] = "text", ["text"] = text } },
            };
            if (isError) result["isError"] = true;
            return result;
        }
    }
}
