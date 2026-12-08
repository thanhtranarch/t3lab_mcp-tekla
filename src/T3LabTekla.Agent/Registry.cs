using System;
using System.Collections.Generic;
using System.Linq;
using Tekla.Structures.Model;

namespace T3LabTekla.Agent
{
    internal enum ToolKind
    {
        /// <summary>Reads only.</summary>
        Read,
        /// <summary>Changes the model: one Model.CommitChanges(message) at the end (one Undo step in Tekla); a failed call commits what it edited at once (Rpc).</summary>
        Write,
    }

    internal delegate object ToolHandler(Model model, Args args);

    internal sealed class ToolDef
    {
        public string Name, Title, Description;
        public Dictionary<string, object> Schema;
        public ToolKind Kind;
        public ToolHandler Handler;
        public bool Destructive;
        /// <summary>A Read tool that also writes a file (a report): not advertised as read-only.</summary>
        public bool WritesFiles;
        /// <summary>Runs without the Tekla slot and without a Tekla connection (t3lab_narrate).</summary>
        public bool Background;
        /// <summary>Review before apply (dry_run + preview_token, Preview.cs): the tool works out its change before it edits.</summary>
        public ToolPlanner Planner;
        /// <summary>Why these arguments have no preview (e.g. geometry), or null.</summary>
        public Func<Args, string> NoPreview;

        public bool Preview => Planner != null;
    }

    internal static class Registry
    {
        static readonly Dictionary<string, ToolDef> Tools = new Dictionary<string, ToolDef>(StringComparer.Ordinal);
        static readonly List<string> Order = new List<string>();

        public static int Count => Tools.Count;

        public static IEnumerable<ToolDef> All => Order.Select(n => Tools[n]);

        public static void Build()
        {
            Tools.Clear();
            Order.Clear();
            StatusTools.Register();
            QueryTools.Register();
            CreateTools.Register();
            ModifyTools.Register();
            FileTools.Register();
        }

        public static void Add(string name, string title, ToolKind kind, string description, string schema, ToolHandler handler,
            bool destructive = false, bool writesFiles = false, bool background = false)
        {
            if (!Tools.ContainsKey(name)) Order.Add(name);
            Tools[name] = new ToolDef
            {
                Name = name, Title = title, Kind = kind, Description = description, Schema = Json.Schema(schema),
                Handler = handler, Destructive = destructive, WritesFiles = writesFiles, Background = background,
            };
        }

        /// <summary>
        /// A write tool with review before apply: the planner reads the objects and returns the plan; a normal call runs the
        /// plan's edits, a dry run only shows them. Its schema lists dry_run and preview_token.
        /// </summary>
        public static void AddPlanned(string name, string title, string description, string schema, ToolPlanner planner,
            bool destructive = false, Func<Args, string> noPreview = null)
        {
            Add(name, title, ToolKind.Write, description, schema, (m, a) => planner(m, a).Execute(), destructive);
            ToolDef def = Tools[name];
            def.Planner = planner;
            def.NoPreview = noPreview;
            if (!def.Schema.TryGetValue("properties", out object p) || !(p is Dictionary<string, object> props))
                def.Schema["properties"] = props = new Dictionary<string, object>();
            props[Preview.DryRunArg] = new Dictionary<string, object> { ["type"] = "boolean", ["description"] = DryRunDescription };
            props[Preview.PreviewTokenArg] = new Dictionary<string, object> { ["type"] = "string", ["description"] = PreviewTokenDescription };
        }

        const string DryRunDescription =
            "Preview only: change nothing; read the objects and work out the change (computed, not run in Tekla) and return changes " +
            "[{id, uniqueId, category, name, field, before, after}], warnings, errors and a preview_token";

        const string PreviewTokenDescription =
            "Apply exactly what a dry run previewed: the preview_token it returned, with the same arguments. Refused (stale_preview, " +
            "nothing changed) when the objects changed since the preview";

        /// <summary>The tools that take dry_run + preview_token (health lists them).</summary>
        public static IEnumerable<string> PreviewTools => All.Where(t => t.Preview).Select(t => t.Name);

        public static ToolDef Get(string name) => Tools.TryGetValue(name, out var t) ? t : null;

        public static object ListJson() => new Dictionary<string, object>
        {
            ["tools"] = All.Select(t => (object)new Dictionary<string, object>
            {
                ["name"] = t.Name,
                ["title"] = t.Title,
                ["description"] = t.Description,
                ["inputSchema"] = t.Schema,
                ["annotations"] = new Dictionary<string, object>
                {
                    ["title"] = t.Title,
                    ["readOnlyHint"] = t.Kind == ToolKind.Read && !t.WritesFiles,
                    ["destructiveHint"] = t.Destructive,
                    ["openWorldHint"] = false,
                },
            }).ToList(),
        };
    }

    /// <summary>Helpers to write JSON schemas compactly (single quotes, so no quotes inside descriptions).</summary>
    internal static class Sch
    {
        public static string Obj(params string[] props) => ObjR("", props);

        public static string ObjR(string required, params string[] props)
        {
            string req = string.IsNullOrEmpty(required)
                ? ""
                : ",'required':[" + string.Join(",", required.Split(',').Select(r => "'" + r.Trim() + "'")) + "]";
            return "{'type':'object','properties':{" + string.Join(",", props) + "}" + req + "}";
        }

        public static string P(string name, string schema) => "'" + name + "':" + schema;
        public static string Str(string d) => "{'type':'string','description':'" + d + "'}";
        public static string Num(string d) => "{'type':'number','description':'" + d + "'}";
        public static string Int(string d) => "{'type':'integer','description':'" + d + "'}";
        public static string Bool(string d) => "{'type':'boolean','description':'" + d + "'}";
        public static string Any(string d) => "{'description':'" + d + "'}";
        public static string Strs(string d) => "{'type':'array','items':{'type':'string'},'description':'" + d + "'}";
        public static string Pt(string d) => "{'type':'array','items':{'type':'number'},'minItems':2,'maxItems':3,'description':'" + d + "'}";
        public static string Pts(string d) => "{'type':'array','items':{'type':'array','items':{'type':'number'}},'description':'" + d + "'}";
        public static string Enum(string d, params string[] values) =>
            "{'type':'string','enum':[" + string.Join(",", values.Select(v => "'" + v + "'")) + "],'description':'" + d + "'}";
        public static string ObjAny(string d) => "{'type':'object','description':'" + d + "'}";

        public const string Ids = "'ids':{'type':'array','items':{'type':'integer'},'description':'Object ids (from query_objects, get_selection or a create tool)'}";
        public const string Limit = "'limit':{'type':'integer','description':'Max rows returned (default 200)'}";
        public const string OffsetP = "'offset':{'type':'integer','description':'Rows to skip, for paging'}";
    }
}
