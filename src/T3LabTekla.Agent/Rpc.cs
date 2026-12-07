using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Threading;

namespace T3LabTekla.Agent
{
    /// <summary>Handles one request line from the bridge. Methods: health, tools/list, tools/call.</summary>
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
            var p = new Args(rawParams);
            try
            {
                object result;
                switch (method)
                {
                    case "health": result = Health(); break;
                    case "tools/list": result = Registry.ListJson(); break;
                    case "tools/call":
                        result = CallTool(p.ReqStr("name"), new Args(p.Raw("arguments")), ClientKey(p.Raw("client")),
                            p.Str("lane"), p.Num("queue_wait_s", 0), p.Num("sent_at", 0));
                        break;
                    default: return Error(id, -32601, "Unknown method: " + method);
                }
                return Json.Write(new Dictionary<string, object> { ["id"] = id, ["result"] = result });
            }
            catch (Exception ex)
            {
                Log.Error(method + ": " + ex);
                return Error(id, -32603, ex.Message);
            }
        }

        static string Error(object id, int code, string message) =>
            Json.Write(new Dictionary<string, object>
            {
                ["id"] = id,
                ["error"] = new Dictionary<string, object> { ["code"] = code, ["message"] = message },
            });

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
                ["tekla"] = Entry.TeklaVersion,
                ["build"] = Entry.BuildFor,
                ["model"] = Entry.ModelName,
                ["connected"] = Entry.Connected,
                ["paused"] = Paused,
                ["calls"] = Interlocked.Read(ref Entry.CallCount),
                ["queue"] = q,
            };
        }

        /// <summary>Pause on the T3Lab Agent Bar: Tekla has no bar of its own, so a file says "no AI changes".</summary>
        internal static bool Paused => File.Exists(Path.Combine(Log.DataDir, "paused"));

        const int DefaultQueueWaitMs = 60000, MaxQueueWaitMs = 30 * 60 * 1000;

        static object CallTool(string name, Args args, string client, string lane, double queueWaitS, double sentAt)
        {
            ToolDef def = Registry.Get(name);
            if (def == null) return ErrorResult($"Unknown tool '{name}'. Call tools/list (or get_status) to see the tools.");
            Interlocked.Increment(ref Entry.CallCount);
            var sw = Stopwatch.StartNew();
            string outcome = "ok";
            int deadlineMs = queueWaitS > 0 ? (int)Math.Min(queueWaitS * 1000, MaxQueueWaitMs) : DefaultQueueWaitMs;
            if (sentAt > 0)   // the bridge's clock: time on the wire counts against the deadline too
            {
                double onWire = (DateTime.UtcNow - new DateTime(1970, 1, 1, 0, 0, 0, DateTimeKind.Utc)).TotalSeconds - sentAt;
                if (onWire > 0 && onWire < 3600) deadlineMs = Math.Max(1, deadlineMs - (int)(onWire * 1000));
            }
            try
            {
                if (def.Kind == ToolKind.Write && Paused)
                {
                    outcome = "paused";
                    return Coded("paused_by_user", "The user paused AI changes in Tekla Structures (T3Lab Agent Bar). Nothing was changed.",
                        true, "Do read-only work meanwhile, or ask the user to press Resume Tekla on the T3Lab Agent Bar.");
                }
                if (def.Background) return Success(def.Handler(null, args));
                using (Entry.Queue.Enter(client, name, lane, deadlineMs))
                {
                    var model = Entry.RequireModel();
                    object value = def.Handler(model, args);
                    if (def.Kind == ToolKind.Write) model.CommitChanges();
                    return Success(value);
                }
            }
            catch (Conductor.BusyException be)
            {
                outcome = "busy: " + be.Message;
                return BusyResult(be, deadlineMs / 1000.0);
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

        static object Coded(string code, string message, bool retryable, string hint) =>
            Text(Json.Write(new Dictionary<string, object>
            {
                ["error_code"] = code, ["message"] = message, ["retryable"] = retryable, ["nothing_ran"] = true, ["hint"] = hint,
            }), true);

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
