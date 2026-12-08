using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using Tekla.Structures.Geometry3d;
using Tekla.Structures.Model;

namespace T3LabTekla.Agent
{
    /// <summary>Tekla Open API helpers shared by the tools: object lookup, info rows, points.</summary>
    internal static class Tk
    {
        public static double R(double v) => Math.Round(v, 3);

        public static double[] P(Point p) => p == null ? null : new[] { R(p.X), R(p.Y), R(p.Z) };

        public static ModelObject Get(Model model, int id)
        {
            ModelObject o = model.SelectModelObject(new Tekla.Structures.Identifier(id));
            if (o == null) throw new ToolError($"No object with id {id} in the model (query_objects lists them).");
            return o;
        }

        public static List<ModelObject> GetAll(Model model, IEnumerable<int> ids) => ids.Select(i => Get(model, i)).ToList();

        public static T As<T>(ModelObject o) where T : ModelObject =>
            o as T ?? throw new ToolError($"Object {o.Identifier.ID} is a {o.GetType().Name}, not a {typeof(T).Name}.");

        public static List<ModelObject> Items(ModelObjectEnumerator e)
        {
            var list = new List<ModelObject>();
            if (e == null) return list;
            while (e.MoveNext())
                if (e.Current != null) list.Add(e.Current);
            return list;
        }

        public static string Report(ModelObject o, string name)
        {
            string s = "";
            if (o.GetReportProperty(name, ref s) && !string.IsNullOrEmpty(s)) return s;
            double d = 0;
            if (o.GetReportProperty(name, ref d)) return d.ToString("0.###", System.Globalization.CultureInfo.InvariantCulture);
            int i = 0;
            if (o.GetReportProperty(name, ref i)) return i.ToString(System.Globalization.CultureInfo.InvariantCulture);
            return null;
        }

        public static object ReportValue(ModelObject o, string name)
        {
            string s = "";
            if (o.GetReportProperty(name, ref s) && !string.IsNullOrEmpty(s)) return s;
            double d = 0;
            if (o.GetReportProperty(name, ref d)) return R(d);
            int i = 0;
            if (o.GetReportProperty(name, ref i)) return i;
            return null;
        }

        public static string Kind(ModelObject o)
        {
            if (o is Beam b) return b.Type == Beam.BeamTypeEnum.COLUMN ? "column" : b.Type.ToString().ToLowerInvariant();
            if (o is ContourPlate) return "plate";
            if (o is PolyBeam) return "polybeam";
            if (o is Assembly) return "assembly";
            if (o is BoltGroup) return "bolt";
            if (o is BaseWeld) return "weld";
            if (o is Grid) return "grid";
            if (o is BaseComponent) return "component";
            return o.GetType().Name.ToLowerInvariant();
        }

        /// <summary>One row for query results; full adds report and user properties.</summary>
        public static Dictionary<string, object> Info(ModelObject o, bool full)
        {
            var d = new Dictionary<string, object>
            {
                ["id"] = o.Identifier.ID,
                ["guid"] = o.Identifier.GUID.ToString(),
                ["type"] = Kind(o),
            };
            if (o is Part part)
            {
                d["name"] = part.Name;
                d["profile"] = part.Profile?.ProfileString;
                d["material"] = part.Material?.MaterialString;
                d["class"] = part.Class;
                d["finish"] = part.Finish;
                d["part_pos"] = Report(o, "PART_POS");
                d["assembly_pos"] = Report(o, "ASSEMBLY_POS");
                if (part is Beam beam)
                {
                    d["start"] = P(beam.StartPoint);
                    d["end"] = P(beam.EndPoint);
                }
                else if (part is ContourPlate plate)
                {
                    d["contour"] = PointsOf(plate.Contour?.ContourPoints);
                }
                else if (part is PolyBeam poly)
                {
                    d["contour"] = PointsOf(poly.Contour?.ContourPoints);
                }
                if (full)
                {
                    d["position"] = new Dictionary<string, object>
                    {
                        ["depth"] = part.Position.Depth.ToString(), ["depth_offset"] = R(part.Position.DepthOffset),
                        ["plane"] = part.Position.Plane.ToString(), ["plane_offset"] = R(part.Position.PlaneOffset),
                        ["rotation"] = part.Position.Rotation.ToString(), ["rotation_offset"] = R(part.Position.RotationOffset),
                    };
                    foreach (string r in new[] { "LENGTH", "WEIGHT", "AREA", "VOLUME", "HEIGHT", "WIDTH" })
                        d[r.ToLowerInvariant()] = ReportValue(o, r);
                    Assembly a = part.GetAssembly();
                    if (a != null) d["assembly_id"] = a.Identifier.ID;
                }
            }
            else if (o is Assembly asm)
            {
                d["name"] = asm.Name;
                d["assembly_pos"] = Report(o, "ASSEMBLY_POS");
                ModelObject main = asm.GetMainPart();
                if (main != null) d["main_part_id"] = main.Identifier.ID;
                d["secondaries"] = asm.GetSecondaries()?.Count ?? 0;
            }
            else if (o is BoltGroup bolts)
            {
                d["size"] = R(bolts.BoltSize);
                d["standard"] = bolts.BoltStandard;
                d["bolted_to"] = bolts.PartToBoltTo?.Identifier.ID;
                d["first"] = P(bolts.FirstPosition);
                d["second"] = P(bolts.SecondPosition);
            }
            else if (o is BaseWeld weld)
            {
                d["main_id"] = weld.MainObject?.Identifier.ID;
                d["secondary_id"] = weld.SecondaryObject?.Identifier.ID;
                d["size"] = R(weld.SizeAbove);
                d["shop"] = weld.ShopWeld;
            }
            else if (o is Grid grid)
            {
                d["x"] = grid.CoordinateX;
                d["y"] = grid.CoordinateY;
                d["z"] = grid.CoordinateZ;
                d["labels_x"] = grid.LabelX;
                d["labels_y"] = grid.LabelY;
                d["labels_z"] = grid.LabelZ;
                d["origin"] = P(grid.Origin);
            }
            else if (o is BaseComponent comp)
            {
                d["name"] = comp.Name;
                d["number"] = comp.Number;
            }
            if (full)
            {
                if (o.GetPhase(out Phase phase)) d["phase"] = phase.PhaseNumber;
                d["user_properties"] = UserProperties(o);
            }
            return d;
        }

        static List<object> PointsOf(ArrayList points)
        {
            var list = new List<object>();
            if (points == null) return list;
            foreach (var p in points)
                if (p is Point pt) list.Add(P(pt));
            return list;
        }

        public static Dictionary<string, object> UserProperties(ModelObject o)
        {
            var d = new Dictionary<string, object>();
            var s = new Hashtable();
            var f = new Hashtable();
            var i = new Hashtable();
            o.GetStringUserProperties(ref s);
            o.GetDoubleUserProperties(ref f);
            o.GetIntegerUserProperties(ref i);
            foreach (DictionaryEntry e in s) d[Convert.ToString(e.Key)] = e.Value;
            foreach (DictionaryEntry e in f) d[Convert.ToString(e.Key)] = e.Value is double v ? R(v) : e.Value;
            foreach (DictionaryEntry e in i) d[Convert.ToString(e.Key)] = e.Value;
            return d;
        }

        /// <summary>Simple * wildcard, case-insensitive; no wildcard = contains.</summary>
        public static bool Like(string value, string pattern)
        {
            if (string.IsNullOrEmpty(pattern)) return true;
            value = value ?? "";
            if (!pattern.Contains("*")) return value.IndexOf(pattern, StringComparison.OrdinalIgnoreCase) >= 0;
            string rx = "^" + System.Text.RegularExpressions.Regex.Escape(pattern).Replace("\\*", ".*") + "$";
            return System.Text.RegularExpressions.Regex.IsMatch(value, rx, System.Text.RegularExpressions.RegexOptions.IgnoreCase);
        }

        public static TEnum Enum<TEnum>(Args a, string key, TEnum def) where TEnum : struct
        {
            string s = a.Str(key);
            if (string.IsNullOrWhiteSpace(s)) return def;
            if (System.Enum.TryParse(s.Trim().ToUpperInvariant(), out TEnum v)) return v;
            throw new ToolError($"'{key}' must be one of {string.Join(", ", System.Enum.GetNames(typeof(TEnum)))}.");
        }

        public static void ApplyPosition(Position pos, Args a)
        {
            pos.Depth = Enum(a, "depth", pos.Depth);
            pos.Plane = Enum(a, "plane", pos.Plane);
            pos.Rotation = Enum(a, "rotation", pos.Rotation);
            if (a.Has("depth_offset")) pos.DepthOffset = a.Num("depth_offset", 0);
            if (a.Has("plane_offset")) pos.PlaneOffset = a.Num("plane_offset", 0);
            if (a.Has("rotation_offset")) pos.RotationOffset = a.Num("rotation_offset", 0);
        }

        public static void ApplyPart(Part part, Args a)
        {
            if (a.Has("name")) part.Name = a.Str("name");
            if (a.Has("profile")) part.Profile.ProfileString = a.Str("profile");
            if (a.Has("material")) part.Material.MaterialString = a.Str("material");
            if (a.Has("class")) part.Class = a.Str("class");
            if (a.Has("finish")) part.Finish = a.Str("finish");
            ApplyPosition(part.Position, a);
        }

        public static void Check(bool ok, string what)
        {
            if (!ok) throw new ToolError(what + " failed in Tekla Structures (check the values: profile and material must exist in the catalogs).");
        }

        /// <summary>
        /// Calls to the Open API that edit the model in the running call (Insert, Modify, Delete, SetUserProperty, SetPhase,
        /// MoveObject, CopyObject, a macro). Rpc.CallTool resets it before a Write tool and, when the tool fails after one, commits
        /// those edits at once (Model.CommitChanges), so they never ride along with the next write. One call at a time
        /// (Conductor), so one counter.
        /// </summary>
        public static int Writes;

        /// <summary>Counts an edit, then runs it: an edit that throws half way is counted too.</summary>
        public static T Edit<T>(Func<T> op)
        {
            Writes++;
            return op();
        }

        /// <summary>An edit that answers true / false, checked like Check.</summary>
        public static void Do(Func<bool> op, string what) => Check(Edit(op), what);

        public const string PartProps =
            "'name':{'type':'string','description':'Part name, e.g. BEAM'}," +
            "'profile':{'type':'string','description':'Profile from the profile catalog, e.g. HEA300, IPE200, PL20*200'}," +
            "'material':{'type':'string','description':'Material from the material catalog, e.g. S235JR, C30/37'}," +
            "'class':{'type':'string','description':'Class number as text (colour in Tekla), e.g. 3'}," +
            "'finish':{'type':'string','description':'Finish'}," +
            "'depth':{'type':'string','enum':['MIDDLE','FRONT','BEHIND'],'description':'Position depth'}," +
            "'plane':{'type':'string','enum':['MIDDLE','LEFT','RIGHT'],'description':'Position on plane'}," +
            "'rotation':{'type':'string','enum':['FRONT','TOP','BACK','BELOW'],'description':'Position rotation'}," +
            "'depth_offset':{'type':'number','description':'mm'},'plane_offset':{'type':'number','description':'mm'}," +
            "'rotation_offset':{'type':'number','description':'degrees'}";
    }
}
