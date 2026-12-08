using System;
using System.Collections.Generic;
using System.Linq;
using Tekla.Structures.Model;

namespace T3LabTekla.Agent
{
    /// <summary>One field of one object a call touches: its value now (before) and what the call would make it (after).</summary>
    internal sealed class PlanRow
    {
        public int Id;
        public string Guid, Category, Name, Field, Unit;
        public object Before, After;
        /// <summary>Reads the field again from the model (verify after apply). Throws when it cannot.</summary>
        public Func<Model, object> ReadBack;

        public bool Changes => ArgsHash.Value(Before) != ArgsHash.Value(After);

        public Dictionary<string, object> ToJson()
        {
            var r = new Dictionary<string, object>
            {
                ["id"] = Id.ToString(System.Globalization.CultureInfo.InvariantCulture),
                ["uniqueId"] = Guid,
                ["category"] = Category,
                ["name"] = Name,
                ["field"] = Field,
                ["before"] = Before,
                ["after"] = After,
            };
            if (Unit != null) r["unit"] = Unit;
            return r;
        }
    }

    /// <summary>
    /// What a write tool with review before apply works out before it edits anything: every field it touches (read from the
    /// model), the warnings a computed preview can give, the answer, and Execute, which makes the edits (Tk.Do / Tk.Edit,
    /// no commit). The same plan runs on a normal call, on a dry run (Execute not called) and on an apply, so a preview
    /// shows what the call does.
    /// </summary>
    internal sealed class Plan
    {
        /// <summary>Every touched field, changed or not (the fingerprint covers them all; the change list only the changed ones).</summary>
        public readonly List<PlanRow> Fields = new List<PlanRow>();
        public readonly List<object> Warnings = new List<object>();
        /// <summary>What the tool answers; Execute may answer more (e.g. the objects as they are after Modify).</summary>
        public Dictionary<string, object> Result = new Dictionary<string, object>();
        public Func<object> Execute;

        public PlanRow Add(ModelObject o, string field, object before, object after, string unit, Func<Model, object> readBack)
        {
            var row = new PlanRow
            {
                Id = o.Identifier.ID,
                Guid = Safe(() => o.Identifier.GUID.ToString()),
                Category = Safe(() => Tk.Kind(o)),
                Name = Safe(() => (o as Part)?.Name ?? (o as Assembly)?.Name ?? (o as BaseComponent)?.Name),
                Field = field,
                Before = before,
                After = after,
                Unit = unit,
                ReadBack = readBack,
            };
            Fields.Add(row);
            return row;
        }

        public void Warn(string message, IEnumerable<int> ids = null)
        {
            var w = new Dictionary<string, object> { ["message"] = message };
            if (ids != null) w["ids"] = ids.Distinct().Take(200).Select(i => (object)i.ToString(System.Globalization.CultureInfo.InvariantCulture)).ToList();
            Warnings.Add(w);
        }

        static string Safe(Func<string> get)
        {
            try { return get(); }
            catch (Exception) { return null; }
        }
    }

    internal delegate Plan ToolPlanner(Model model, Args args);

    /// <summary>A preview_token that does not match (the "stale_preview" refusal): nothing ran.</summary>
    internal sealed class StalePreviewException : Exception
    {
        public readonly PreviewRefusal Why;

        public StalePreviewException(PreviewRefusal why, string tool, string model) : base(Text(why, tool, model)) => Why = why;

        static string Text(PreviewRefusal why, string tool, string model)
        {
            switch (why)
            {
                case PreviewRefusal.Expired: return $"The preview of {tool} expired. Nothing was changed.";
                case PreviewRefusal.Used: return $"That preview of {tool} was already used. Nothing was changed.";
                case PreviewRefusal.ToolMismatch: return $"That preview_token is for another tool, not {tool}. Nothing was changed.";
                case PreviewRefusal.ArgumentsChanged: return $"The arguments of {tool} differ from the previewed ones. Nothing was changed.";
                case PreviewRefusal.DocumentMismatch: return $"That preview was made in another Tekla model, not '{model}'. Nothing was changed.";
                case PreviewRefusal.DocumentChanged: return $"The objects {tool} touches changed in '{model}' since the preview. Nothing was changed.";
                default: return $"Unknown preview_token (Tekla or the T3Lab agent restarted since the preview?). Nothing was changed.";
            }
        }
    }

    /// <summary>
    /// Review before apply for the write tools registered with a planner (docs/review-before-apply.md).
    ///
    /// Dry run (dry_run=true), preview_fidelity "computed": the planner reads the objects and works out the change without
    /// calling Insert, Modify, Delete, SetUserProperty or SetPhase, because the Open API gives no roll back of uncommitted
    /// edits we can rely on [ASSUMPTION: none found in the API pages read, Harness C.2 A3]. Warnings that Tekla raises only on
    /// a real run (catalog checks, numbering, connections) are not known; the answer says so.
    ///
    /// Apply (preview_token=...): the planner runs again; the token is redeemed against the tool, the argument hash, the model
    /// and the fingerprint of the touched objects (PreviewTokens.cs); then the plan's edits run and Model.CommitChanges(message) once
    /// (one undo step in Tekla [ASSUMPTION: several edits in one commit undo as one step, not verified]), and each changed
    /// field is read back (verify).
    /// </summary>
    internal static class Preview
    {
        /// <summary>The health capability the bridge and T3Lab Harness look for.</summary>
        public const string Capability = "dry_run";
        public const string Fidelity = "computed";
        public const string DryRunArg = "dry_run", PreviewTokenArg = "preview_token";
        const int MaxRows = 5000;

        internal static readonly PreviewTokens Tokens = new PreviewTokens();

        /// <summary>What identifies the open model: its folder [ASSUMPTION: ModelInfo.ModelPath is the model folder], else its name.</summary>
        public static string DocKey(Model model)
        {
            ModelInfo info = model.GetInfo();
            string path = info.ModelPath;
            return string.IsNullOrEmpty(path) ? "unsaved:" + info.ModelName : path;
        }

        static string ModelTitle(Model model)
        {
            try { return model.GetInfo().ModelName; }
            catch (Exception) { return "the model"; }
        }

        /// <summary>
        /// The message every write of this agent commits with (Model.CommitChanges(string), "the message to be saved with the
        /// commit" in the Open API reference), given back as undo_name [ASSUMPTION: Tekla's undo list shows it; not verified].
        /// </summary>
        public static string UndoName(ToolDef def) => "T3Lab: " + def.Title;

        /// <summary>One commit, with the tool's name as its message.</summary>
        public static bool Commit(Model model, string message) => model.CommitChanges(message);

        static string State(string key, Plan plan) =>
            Fingerprint.Of(key, plan.Fields.Select(f => new KeyValuePair<string, object>(Fingerprint.Key(f.Id + "/" + f.Guid, f.Field), f.Before)));

        static Dictionary<string, object> Effects(List<PlanRow> changed)
        {
            int deleted = changed.Where(r => r.Field == "exists" && Equals(r.Before, true) && Equals(r.After, false)).Select(r => r.Id).Distinct().Count();
            int created = changed.Where(r => r.Field == "exists" && Equals(r.Before, false) && Equals(r.After, true)).Select(r => r.Id).Distinct().Count();
            int modified = changed.Where(r => r.Field != "exists").Select(r => r.Id).Distinct().Count();
            return new Dictionary<string, object> { ["created"] = created, ["modified"] = modified, ["deleted"] = deleted };
        }

        static Dictionary<string, object> Error(string id, string field, string message) =>
            new Dictionary<string, object> { ["id"] = id, ["field"] = field, ["message"] = message };

        // ---------------------------------------------------------------- dry run

        public static object DryRun(Model model, ToolDef def, Args args)
        {
            Plan plan = null;
            var errors = new List<object>();
            try { plan = def.Planner(model, args); }
            catch (ToolError te) { errors.Add(Error(null, null, te.Message)); }

            List<PlanRow> changed = plan?.Fields.Where(f => f.Changes).ToList() ?? new List<PlanRow>();
            bool canApply = plan != null;
            string key = DocKey(model);
            PreviewTicket ticket = canApply
                ? Tokens.Issue(def.Name, ArgsHash.Of(args.ToDictionary()), key, ModelTitle(model), State(key, plan), null)
                : null;

            var answer = new Dictionary<string, object>(plan?.Result ?? new Dictionary<string, object>());
            var warnings = new List<object>(plan?.Warnings ?? new List<object>());
            answer["dry_run"] = true;
            answer["tool"] = def.Name;
            answer["preview_fidelity"] = Fidelity;
            answer["changes"] = changed.Take(MaxRows).Select(r => (object)r.ToJson()).ToList();
            answer["changes_total"] = changed.Count;
            answer["warnings"] = warnings;
            answer["errors"] = errors;
            answer["effects"] = Effects(changed);
            answer["can_apply"] = canApply;
            answer["preview_token"] = ticket?.Token;
            if (ticket != null) answer["expires_in_s"] = (int)Tokens.Ttl.TotalSeconds;
            answer["state_check"] = "the objects this change touches";
            answer["undo_name"] = UndoName(def);
            answer["note"] = canApply
                ? "Nothing was changed. Computed from the objects' current values, not run in Tekla: checks Tekla makes only on a real run " +
                  "are not known. To apply exactly this, call the same tool with the same arguments and preview_token (once, within " +
                  (int)Tokens.Ttl.TotalMinutes + " min, while these objects stay as they are)."
                : "Nothing was changed, and this call cannot be applied as it is: see errors.";
            return answer;
        }

        // ---------------------------------------------------------------- apply

        /// <summary>Redeems the token, makes the edits, commits once and reads the changed fields back. Commits itself.</summary>
        public static object Apply(Model model, ToolDef def, Args args, string token)
        {
            string key = DocKey(model);
            string hash = ArgsHash.Of(args.ToDictionary());
            Plan plan = null;
            string state;
            try
            {
                plan = def.Planner(model, args);
                state = State(key, plan);
            }
            catch (ToolError te)
            {
                // an object is gone, or no longer what it was: the token is spent, and refused as model_changed
                state = "unreadable: " + te.Message;
            }
            PreviewRefusal why = Tokens.Redeem(token, def.Name, hash, key, state, out PreviewTicket ticket);
            if (why == PreviewRefusal.None && plan == null) why = PreviewRefusal.DocumentChanged;
            if (why != PreviewRefusal.None) throw new StalePreviewException(why, def.Name, ticket?.DocTitle ?? ModelTitle(model));

            List<PlanRow> changed = plan.Fields.Where(f => f.Changes).ToList();
            object result = plan.Execute();
            var errors = new List<object>();
            if (!Commit(model, UndoName(def))) errors.Add(Error(null, null, "Tekla Structures did not confirm the commit (Model.CommitChanges answered false)."));

            var verify = new VerifyCheck();
            foreach (PlanRow r in changed)
            {
                object actual = null;
                bool ok;
                try
                {
                    actual = r.ReadBack(model);
                    ok = true;
                }
                catch (Exception) { ok = false; }
                verify.Add(r.Id.ToString(System.Globalization.CultureInfo.InvariantCulture), r.Field, r.After, actual, ok);
            }

            var answer = result as Dictionary<string, object> ?? new Dictionary<string, object>();
            if (result != null && !(result is Dictionary<string, object>)) answer["result"] = result;
            answer["applied_preview"] = true;
            answer["tool"] = def.Name;
            answer["preview_fidelity"] = Fidelity;
            answer["changes"] = changed.Take(MaxRows).Select(r => (object)r.ToJson()).ToList();
            answer["changes_total"] = changed.Count;
            answer["warnings"] = new List<object>(plan.Warnings);
            answer["errors"] = errors;
            answer["effects"] = Effects(changed);
            answer["undo_name"] = UndoName(def);
            answer["verify"] = verify.ToJson();
            return answer;
        }
    }
}
