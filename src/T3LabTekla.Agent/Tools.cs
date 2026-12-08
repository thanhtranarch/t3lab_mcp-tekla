using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using Tekla.Structures.Geometry3d;
using Tekla.Structures.Model;
using Tekla.Structures.Model.Operations;
using static T3LabTekla.Agent.Sch;

namespace T3LabTekla.Agent
{
    internal static class StatusTools
    {
        public static void Register()
        {
            Registry.Add("get_status", "Tekla status", ToolKind.Read,
                "The Tekla Structures session: version, open model (name, folder), project info, current phase, selection count. Start here.",
                Obj(), (m, a) =>
                {
                    ModelInfo info = m.GetInfo();
                    ProjectInfo project = m.GetProjectInfo();
                    var sel = new Tekla.Structures.Model.UI.ModelObjectSelector().GetSelectedObjects();
                    return new Dictionary<string, object>
                    {
                        ["tekla"] = Entry.TeklaVersion,
                        ["agent"] = Entry.Version,
                        ["model"] = info.ModelName,
                        ["model_path"] = info.ModelPath,
                        ["current_phase"] = info.CurrentPhase,
                        ["project"] = new Dictionary<string, object>
                        {
                            ["name"] = project.Name, ["number"] = project.ProjectNumber, ["builder"] = project.Builder,
                            ["designer"] = project.Designer, ["object"] = project.Object,
                        },
                        ["selected"] = sel?.GetSize() ?? 0,
                        ["units"] = "mm, degrees",
                        ["paused"] = Rpc.Paused,
                    };
                });
        }
    }

    internal static class QueryTools
    {
        static readonly Dictionary<string, Type[]> Families = new Dictionary<string, Type[]>(StringComparer.OrdinalIgnoreCase)
        {
            ["part"] = new[] { typeof(Beam), typeof(PolyBeam), typeof(ContourPlate) },
            ["beam"] = new[] { typeof(Beam) },
            ["column"] = new[] { typeof(Beam) },
            ["plate"] = new[] { typeof(ContourPlate) },
            ["polybeam"] = new[] { typeof(PolyBeam) },
            ["assembly"] = new[] { typeof(Assembly) },
            ["bolt"] = new[] { typeof(BoltArray), typeof(BoltCircle), typeof(BoltXYList) },
            ["weld"] = new[] { typeof(Weld), typeof(PolygonWeld) },
            ["grid"] = new[] { typeof(Grid) },
            ["component"] = new[] { typeof(Component), typeof(Connection), typeof(Detail), typeof(Seam) },
        };

        public static void Register()
        {
            Registry.Add("query_objects", "Query objects", ToolKind.Read,
                "Find model objects by type and filters (name, profile, material, class; * wildcards, else contains). " +
                "detail=count for a quick total on big models, summary (default) for rows, full adds report and user properties.",
                Obj(P("type", Enum("Object type (default part)", "part", "beam", "column", "plate", "polybeam", "assembly", "bolt", "weld", "grid", "component", "all")),
                    P("name", Str("Name filter")), P("profile", Str("Profile filter, e.g. HEA*")), P("material", Str("Material filter")),
                    P("class", Str("Class filter (exact)")), P("phase", Int("Phase number")),
                    P("detail", Enum("Row detail", "count", "summary", "full")), Limit, OffsetP),
                Query);

            Registry.Add("get_selection", "Get selection", ToolKind.Read,
                "Objects the user has selected in Tekla Structures (ids and summary rows).",
                Obj(P("detail", Enum("Row detail", "summary", "full")), Limit),
                (m, a) =>
                {
                    var objs = Tk.Items(new Tekla.Structures.Model.UI.ModelObjectSelector().GetSelectedObjects());
                    bool full = a.Str("detail") == "full";
                    return new Dictionary<string, object>
                    {
                        ["count"] = objs.Count,
                        ["objects"] = objs.Take(a.Int("limit", 200)).Select(o => (object)Tk.Info(o, full)).ToList(),
                    };
                });

            Registry.Add("get_object_info", "Object info", ToolKind.Read,
                "Everything about objects by id: type, name, profile, material, class, points, position, phase, length, weight, area, " +
                "volume, assembly, user properties.",
                ObjR("ids", Ids), (m, a) => new Dictionary<string, object>
                {
                    ["objects"] = Tk.GetAll(m, a.Ids()).Select(o => (object)Tk.Info(o, true)).ToList(),
                });

            Registry.Add("get_report_properties", "Report properties", ToolKind.Read,
                "Read Tekla report properties of objects, e.g. WEIGHT, LENGTH, PROFILE, ASSEMBLY_POS, CAST_UNIT_POS, NUMBER, or a user property name.",
                ObjR("ids,properties", Ids, P("properties", Strs("Report property names"))),
                (m, a) =>
                {
                    var names = a.Strs("properties");
                    return new Dictionary<string, object>
                    {
                        ["objects"] = Tk.GetAll(m, a.Ids()).Select(o =>
                        {
                            var row = new Dictionary<string, object> { ["id"] = o.Identifier.ID };
                            foreach (string n in names) row[n] = Tk.ReportValue(o, n);
                            return (object)row;
                        }).ToList(),
                    };
                });

            Registry.Add("list_phases", "List phases", ToolKind.Read, "Phases of the model (number, name, comment, current).", Obj(),
                (m, a) =>
                {
                    int current = m.GetInfo().CurrentPhase;
                    var list = new List<object>();
                    foreach (Phase p in m.GetPhases())
                        list.Add(new Dictionary<string, object>
                        {
                            ["number"] = p.PhaseNumber, ["name"] = p.PhaseName, ["comment"] = p.PhaseComment, ["current"] = p.PhaseNumber == current,
                        });
                    return new Dictionary<string, object> { ["phases"] = list };
                });

            Registry.Add("list_drawings", "List drawings", ToolKind.Read,
                "Drawings of the model (type, name, mark, titles). Needs the Tekla drawing API to answer.", Obj(Limit),
                (m, a) =>
                {
                    var dh = new Tekla.Structures.Drawing.DrawingHandler();
                    if (!dh.GetConnectionStatus()) throw new ToolError("The Tekla drawing API is not answering.");
                    var list = new List<object>();
                    var e = dh.GetDrawings();
                    int limit = a.Int("limit", 200), total = 0;
                    while (e.MoveNext())
                    {
                        total++;
                        if (list.Count >= limit) continue;
                        var d = e.Current;
                        list.Add(new Dictionary<string, object>
                        {
                            ["type"] = d.GetType().Name, ["name"] = d.Name, ["mark"] = d.Mark, ["title1"] = d.Title1, ["title2"] = d.Title2,
                            ["title3"] = d.Title3,
                        });
                    }
                    return new Dictionary<string, object> { ["count"] = total, ["drawings"] = list };
                });
        }

        static object Query(Model m, Args a)
        {
            string type = a.Str("type", "part").Trim().ToLowerInvariant();
            ModelObjectEnumerator e;
            var selector = m.GetModelObjectSelector();
            if (type == "all") e = selector.GetAllObjects();
            else if (Families.TryGetValue(type, out Type[] types)) e = selector.GetAllObjectsWithType(types);
            else if (System.Enum.TryParse(type.ToUpperInvariant(), out ModelObject.ModelObjectEnum kind)) e = selector.GetAllObjectsWithType(kind);
            else throw new ToolError($"Unknown type '{type}'. Use part, beam, column, plate, polybeam, assembly, bolt, weld, grid, component or all.");

            string name = a.Str("name"), profile = a.Str("profile"), material = a.Str("material"), cls = a.Str("class");
            int phase = a.Int("phase", -1);
            string detail = a.Str("detail", "summary");
            int limit = a.Int("limit", 200), offset = a.Int("offset", 0), total = 0;
            var rows = new List<object>();
            while (e.MoveNext())
            {
                ModelObject o = e.Current;
                if (o == null) continue;
                if (type == "column" && !(o is Beam c && c.Type == Beam.BeamTypeEnum.COLUMN)) continue;
                if (type == "beam" && !(o is Beam b && b.Type == Beam.BeamTypeEnum.BEAM)) continue;
                if (name != null || profile != null || material != null || cls != null)
                {
                    if (o is Part p)
                    {
                        if (!Tk.Like(p.Name, name) || !Tk.Like(p.Profile?.ProfileString, profile) || !Tk.Like(p.Material?.MaterialString, material)) continue;
                        if (cls != null && !string.Equals(p.Class, cls, StringComparison.OrdinalIgnoreCase)) continue;
                    }
                    else if (o is Assembly asm)
                    {
                        if (!Tk.Like(asm.Name, name) || profile != null || material != null || cls != null) continue;
                    }
                    else continue;
                }
                if (phase >= 0 && !(o.GetPhase(out Phase ph) && ph.PhaseNumber == phase)) continue;
                total++;
                if (detail == "count" || total <= offset || rows.Count >= limit) continue;
                rows.Add(Tk.Info(o, detail == "full"));
            }
            var result = new Dictionary<string, object> { ["count"] = total };
            if (detail != "count")
            {
                result["objects"] = rows;
                if (offset + rows.Count < total) result["next_offset"] = offset + rows.Count;
            }
            return result;
        }
    }

    internal static class CreateTools
    {
        public static void Register()
        {
            Registry.Add("create_beam", "Create beam", ToolKind.Write,
                "Create a beam (or column, panel, footing) between two points in mm. Returns its id.",
                ObjR("start,end", P("start", Pt("Start point [x, y, z] mm")), P("end", Pt("End point [x, y, z] mm")),
                    P("kind", Enum("Beam type (default beam)", "beam", "column", "panel", "strip_footing", "pad_footing")), Tk.PartProps),
                (m, a) =>
                {
                    var beam = new Beam(Tk.Enum(a, "kind", Beam.BeamTypeEnum.BEAM))
                    {
                        StartPoint = a.ReqPt("start"),
                        EndPoint = a.ReqPt("end"),
                    };
                    beam.Name = "BEAM";
                    beam.Profile.ProfileString = "HEA300";
                    beam.Material.MaterialString = "S235JR";
                    beam.Class = "3";
                    Tk.ApplyPart(beam, a);
                    Tk.Do(() => beam.Insert(), "Inserting the beam");
                    return Tk.Info(beam, false);
                });

            Registry.Add("create_column", "Create column", ToolKind.Write,
                "Create a column standing on a base point, height in mm (default 3000). Returns its id.",
                ObjR("base", P("base", Pt("Base point [x, y, z] mm")), P("height", Num("Height mm (default 3000)")), Tk.PartProps),
                (m, a) =>
                {
                    Point b = a.ReqPt("base");
                    var col = new Beam(Beam.BeamTypeEnum.COLUMN)
                    {
                        StartPoint = b,
                        EndPoint = new Point(b.X, b.Y, b.Z + a.Num("height", 3000)),
                    };
                    col.Name = "COLUMN";
                    col.Profile.ProfileString = "HEA300";
                    col.Material.MaterialString = "S235JR";
                    col.Class = "2";
                    Tk.ApplyPart(col, a);
                    Tk.Do(() => col.Insert(), "Inserting the column");
                    return Tk.Info(col, false);
                });

            Registry.Add("create_plate", "Create plate", ToolKind.Write,
                "Create a contour plate (or concrete slab) from 3+ corner points in mm. profile is the thickness, e.g. PL20 or 200.",
                ObjR("points", P("points", Pts("Corner points [[x, y, z], ...] mm, in order")), Tk.PartProps),
                (m, a) =>
                {
                    var pts = a.Pts("points");
                    if (pts.Count < 3) throw new ToolError("A plate needs at least 3 points.");
                    var plate = new ContourPlate();
                    foreach (Point p in pts) plate.AddContourPoint(new ContourPoint(p, null));
                    plate.Name = "PLATE";
                    plate.Profile.ProfileString = "PL20";
                    plate.Material.MaterialString = "S235JR";
                    plate.Class = "4";
                    Tk.ApplyPart(plate, a);
                    Tk.Do(() => plate.Insert(), "Inserting the plate");
                    return Tk.Info(plate, false);
                });

            Registry.Add("create_grid", "Create grid", ToolKind.Write,
                "Create a grid. Coordinates are Tekla grid strings in mm, e.g. x = 0 4000 2*6000, z = 0 3500 7000; labels like A B C, 1 2 3.",
                ObjR("x,y", P("x", Str("X coordinates, e.g. 0 6000 6000")), P("y", Str("Y coordinates")), P("z", Str("Z levels (default 0)")),
                    P("labels_x", Str("X labels, e.g. 1 2 3")), P("labels_y", Str("Y labels, e.g. A B C")), P("labels_z", Str("Level labels")),
                    P("origin", Pt("Origin [x, y, z] mm"))),
                (m, a) =>
                {
                    var g = new Grid
                    {
                        CoordinateX = a.ReqStr("x"),
                        CoordinateY = a.ReqStr("y"),
                        CoordinateZ = a.Str("z", "0"),
                        LabelX = a.Str("labels_x", ""),
                        LabelY = a.Str("labels_y", ""),
                        LabelZ = a.Str("labels_z", ""),
                        Origin = a.Pt("origin", new Point(0, 0, 0)),
                    };
                    Tk.Do(() => g.Insert(), "Inserting the grid");
                    return Tk.Info(g, false);
                });

            Registry.Add("create_bolts", "Create bolt group", ToolKind.Write,
                "Bolt parts together: a bolt array from first to second point, spacing lists in mm (dist_x along the line, dist_y across).",
                ObjR("bolt_to,bolted,first,second", P("bolt_to", Int("Main part id (bolted to)")),
                    P("bolted", "{'type':'array','items':{'type':'integer'},'description':'Part ids to be bolted (first one required)'}"),
                    P("first", Pt("First point mm")), P("second", Pt("Second point mm")),
                    P("size", Num("Bolt diameter mm (default 20)")), P("standard", Str("Bolt standard (default 7990)")),
                    P("dist_x", "{'type':'array','items':{'type':'number'},'description':'Spacing along the line mm (default [100])'}"),
                    P("dist_y", "{'type':'array','items':{'type':'number'},'description':'Spacing across mm (default [0])'}"),
                    P("site", Bool("Site bolts (default true); false = workshop")), P("tolerance", Num("Hole tolerance mm (default 2)"))),
                (m, a) =>
                {
                    var bolted = (a.List("bolted") ?? new object[0]).Cast<object>().Select(o => (int)Args.ToDouble(o, "bolted")).ToList();
                    if (bolted.Count == 0) throw new ToolError("'bolted' needs at least one part id.");
                    var bolts = new BoltArray
                    {
                        PartToBoltTo = Tk.As<Part>(Tk.Get(m, a.Int("bolt_to", 0))),
                        PartToBeBolted = Tk.As<Part>(Tk.Get(m, bolted[0])),
                        FirstPosition = a.ReqPt("first"),
                        SecondPosition = a.ReqPt("second"),
                        BoltSize = a.Num("size", 20),
                        BoltStandard = a.Str("standard", "7990"),
                        BoltType = a.Bool("site", true) ? BoltGroup.BoltTypeEnum.BOLT_TYPE_SITE : BoltGroup.BoltTypeEnum.BOLT_TYPE_WORKSHOP,
                        Tolerance = a.Num("tolerance", 2),
                        CutLength = 100,
                        ThreadInMaterial = BoltGroup.BoltThreadInMaterialEnum.THREAD_IN_MATERIAL_YES,
                        Bolt = true, Washer1 = true, Washer2 = true, Washer3 = true, Nut1 = true, Nut2 = true,
                    };
                    foreach (int id in bolted.Skip(1)) bolts.AddOtherPartToBolt(Tk.As<Part>(Tk.Get(m, id)));
                    foreach (double dx in Nums(a, "dist_x", 100)) bolts.AddBoltDistX(dx);
                    foreach (double dy in Nums(a, "dist_y", 0)) bolts.AddBoltDistY(dy);
                    Tk.Do(() => bolts.Insert(), "Inserting the bolts");
                    return Tk.Info(bolts, false);
                });

            Registry.Add("create_weld", "Create weld", ToolKind.Write,
                "Weld a secondary part to a main part (fillet by default).",
                ObjR("main,secondary", P("main", Int("Main part id")), P("secondary", Int("Secondary part id")),
                    P("size", Num("Weld size mm (default 6)")), P("type", Str("Weld type above, e.g. WELD_TYPE_FILLET (default)")),
                    P("shop", Bool("Shop weld (default true); false = site"))),
                (m, a) =>
                {
                    var weld = new Weld
                    {
                        MainObject = Tk.Get(m, a.Int("main", 0)),
                        SecondaryObject = Tk.Get(m, a.Int("secondary", 0)),
                        SizeAbove = a.Num("size", 6),
                        TypeAbove = Tk.Enum(a, "type", BaseWeld.WeldTypeEnum.WELD_TYPE_FILLET),
                        ShopWeld = a.Bool("shop", true),
                    };
                    Tk.Do(() => weld.Insert(), "Inserting the weld");
                    return Tk.Info(weld, false);
                });
        }

        static IEnumerable<double> Nums(Args a, string key, double def)
        {
            var list = a.List(key);
            if (list == null || list.Count == 0) return new[] { def };
            return list.Cast<object>().Select(o => Args.ToDouble(o, key)).ToList();
        }
    }

    internal static class ModifyTools
    {
        public static void Register()
        {
            Registry.AddPlanned("modify_parts", "Modify parts",
                "Change parts: name, profile, material, class, finish, position; beams also start / end points (mm). " +
                "dry_run previews field changes (not start / end).",
                ObjR("ids", Ids, P("start", Pt("New start point (beams)")), P("end", Pt("New end point (beams)")), Tk.PartProps),
                PlanModifyParts,
                noPreview: a => a.Has("start") || a.Has("end")
                    ? "modify_parts has no preview for start / end (geometry) yet: only for name, profile, material, class, finish and position."
                    : null);

            Registry.AddPlanned("set_user_properties", "Set user properties",
                "Set user-defined attributes (UDAs) on objects: properties = {name: value}; numbers stay numbers (whole numbers as integers).",
                ObjR("ids,properties", Ids, P("properties", ObjAny("UDA name to value"))),
                PlanUserProperties);

            Registry.AddPlanned("set_phase", "Set phase", "Move objects to a phase (by phase number, see list_phases).",
                ObjR("ids,phase", Ids, P("phase", Int("Phase number"))),
                PlanPhase);

            Registry.Add("move_objects", "Move objects", ToolKind.Write, "Move objects by a vector [dx, dy, dz] in mm.",
                ObjR("ids,vector", Ids, P("vector", Pt("Translation [dx, dy, dz] mm"))),
                (m, a) =>
                {
                    Point v = a.ReqPt("vector");
                    var objs = Tk.GetAll(m, a.Ids());
                    foreach (ModelObject o in objs) Tk.Do(() => Operation.MoveObject(o, new Vector(v.X, v.Y, v.Z)), $"Moving {o.Identifier.ID}");
                    return new Dictionary<string, object> { ["moved"] = objs.Count };
                });

            Registry.Add("copy_objects", "Copy objects", ToolKind.Write,
                "Copy objects by a vector [dx, dy, dz] in mm, count times (each copy one vector further). Returns the new ids.",
                ObjR("ids,vector", Ids, P("vector", Pt("Translation [dx, dy, dz] mm")), P("count", Int("Number of copies (default 1)"))),
                (m, a) =>
                {
                    Point v = a.ReqPt("vector");
                    int count = Math.Max(1, Math.Min(500, a.Int("count", 1)));
                    var created = new List<object>();
                    foreach (ModelObject o in Tk.GetAll(m, a.Ids()))
                        for (int i = 1; i <= count; i++)
                        {
                            ModelObject copy = Tk.Edit(() => Operation.CopyObject(o, new Vector(v.X * i, v.Y * i, v.Z * i)));
                            if (copy == null) throw new ToolError($"Copying {o.Identifier.ID} failed in Tekla Structures.");
                            created.Add(copy.Identifier.ID);
                        }
                    return new Dictionary<string, object> { ["created"] = created };
                });

            Registry.AddPlanned("delete_objects", "Delete objects", "Delete objects by id.", ObjR("ids", Ids), PlanDelete, destructive: true);

            Registry.Add("select_objects", "Select objects", ToolKind.Read,
                "Select objects in the Tekla Structures window so the user sees them (an empty list clears the selection).",
                Obj(Ids),
                (m, a) =>
                {
                    var list = new ArrayList();
                    if (a.Has("ids") && a.List("ids").Count > 0) list.AddRange(Tk.GetAll(m, a.Ids()));
                    new Tekla.Structures.Model.UI.ModelObjectSelector().Select(list);
                    return new Dictionary<string, object> { ["selected"] = list.Count };
                });
        }

        // ---------------------------------------------------------------- planners (review before apply, Preview.cs)
        // Each reads every object and field first and edits nothing; Execute makes the edits. A wrong id or a wrong value fails
        // before the first edit.

        static readonly string[] PartTexts = { "name", "profile", "material", "class", "finish" };
        static readonly string[] PartEnums = { "depth", "plane", "rotation" };
        static readonly string[] PartOffsets = { "depth_offset", "plane_offset", "rotation_offset" };

        /// <summary>A part field as the change list shows it (the names of the tool's arguments).</summary>
        static object PartField(Part p, string field)
        {
            switch (field)
            {
                case "name": return p.Name;
                case "profile": return p.Profile?.ProfileString;
                case "material": return p.Material?.MaterialString;
                case "class": return p.Class;
                case "finish": return p.Finish;
                case "depth": return p.Position.Depth.ToString();
                case "plane": return p.Position.Plane.ToString();
                case "rotation": return p.Position.Rotation.ToString();
                case "depth_offset": return Tk.R(p.Position.DepthOffset);
                case "plane_offset": return Tk.R(p.Position.PlaneOffset);
                case "rotation_offset": return Tk.R(p.Position.RotationOffset);
                default: throw new ToolError("Unknown part field " + field);
            }
        }

        static Plan PlanModifyParts(Model m, Args a)
        {
            var parts = Tk.GetAll(m, a.Ids()).Select(o => Tk.As<Part>(o)).ToList();
            Point start = a.Has("start") ? a.ReqPt("start") : null, end = a.Has("end") ? a.ReqPt("end") : null;
            var plan = new Plan();
            foreach (Part part in parts)
            {
                int id = part.Identifier.ID;
                Func<Model, object> back(string f) => mm => PartField(Tk.As<Part>(Tk.Get(mm, id)), f);
                foreach (string f in PartTexts)
                    if (a.Has(f)) plan.Add(part, f, PartField(part, f), a.Str(f), null, back(f));
                if (a.Has("depth")) plan.Add(part, "depth", PartField(part, "depth"), Tk.Enum(a, "depth", part.Position.Depth).ToString(), null, back("depth"));
                if (a.Has("plane")) plan.Add(part, "plane", PartField(part, "plane"), Tk.Enum(a, "plane", part.Position.Plane).ToString(), null, back("plane"));
                if (a.Has("rotation"))
                    plan.Add(part, "rotation", PartField(part, "rotation"), Tk.Enum(a, "rotation", part.Position.Rotation).ToString(), null, back("rotation"));
                foreach (string f in PartOffsets)
                    if (a.Has(f)) plan.Add(part, f, PartField(part, f), Tk.R(a.Num(f, 0)), f == "rotation_offset" ? "degrees" : "mm", back(f));
            }
            if (a.Has("profile") || a.Has("material"))
                plan.Warn("Tekla checks profile and material against its catalogs only when the change runs (a computed preview cannot).");
            if (PartTexts.Take(4).Any(a.Has))
            {
                var stale = parts.Where(pt =>
                {
                    try { return !Operation.IsNumberingUpToDate(pt); }
                    catch (ArgumentException) { return false; }
                }).Select(pt => pt.Identifier.ID).ToList();
                plan.Warn("Part and assembly marks may go out of date: run numbering in Tekla after the change." +
                    (stale.Count > 0 ? $" Numbering is already out of date for {stale.Count} of these parts." : ""), stale.Count > 0 ? stale : null);
            }
            plan.Result = new Dictionary<string, object> { ["modified"] = parts.Count };
            plan.Execute = () =>
            {
                var changed = new List<object>();
                foreach (Part part in parts)
                {
                    Tk.ApplyPart(part, a);
                    if (part is Beam beam)
                    {
                        if (start != null) beam.StartPoint = start;
                        if (end != null) beam.EndPoint = end;
                    }
                    Tk.Do(() => part.Modify(), $"Modifying {part.Identifier.ID}");
                    changed.Add(Tk.Info(part, false));
                }
                return new Dictionary<string, object> { ["modified"] = changed.Count, ["objects"] = changed };
            };
            return plan;
        }

        /// <summary>A UDA value as Tekla stores it: whole numbers as integers, other numbers as doubles, the rest as text.</summary>
        static object UdaValue(object v)
        {
            switch (v)
            {
                case int i: return i;
                case long l when l >= int.MinValue && l <= int.MaxValue: return (int)l;
                case decimal d: return (double)d;
                case double f: return f;
                default: return Convert.ToString(v, CultureInfo.InvariantCulture) ?? "";
            }
        }

        static object UserProperty(ModelObject o, string name) => Tk.UserProperties(o).TryGetValue(name, out object v) ? v : null;

        static Plan PlanUserProperties(Model m, Args a)
        {
            if (!(a.Raw("properties") is Dictionary<string, object> props) || props.Count == 0)
                throw new ToolError("'properties' must be an object {name: value}.");
            var values = props.Select(kv => new KeyValuePair<string, object>(kv.Key, UdaValue(kv.Value))).ToList();
            var objs = Tk.GetAll(m, a.Ids());
            var plan = new Plan();
            foreach (ModelObject o in objs)
            {
                int id = o.Identifier.ID;
                foreach (var kv in values)
                {
                    string name = kv.Key;
                    plan.Add(o, name, UserProperty(o, name), kv.Value is double f ? Tk.R(f) : kv.Value, null, mm => UserProperty(Tk.Get(mm, id), name));
                }
            }
            plan.Warn("Tekla checks UDA names and types only when the change runs (a name not defined for the object type can be refused).");
            plan.Result = new Dictionary<string, object> { ["objects"] = objs.Count, ["properties"] = props.Keys.ToList() };
            plan.Execute = () =>
            {
                foreach (ModelObject o in objs)
                    foreach (var kv in values)
                    {
                        object v = kv.Value;
                        Tk.Do(() => v is int i ? o.SetUserProperty(kv.Key, i)
                                : v is double f ? o.SetUserProperty(kv.Key, f)
                                : o.SetUserProperty(kv.Key, (string)v),
                            $"Setting {kv.Key} on {o.Identifier.ID}");
                    }
                return plan.Result;
            };
            return plan;
        }

        static object PhaseOf(ModelObject o) => o.GetPhase(out Phase p) ? (object)p.PhaseNumber : null;

        static Plan PlanPhase(Model m, Args a)
        {
            int number = a.Int("phase", 0);
            Phase target = null;
            foreach (Phase p in m.GetPhases())
                if (p.PhaseNumber == number) target = p;
            if (target == null) throw new ToolError($"No phase {number} (list_phases shows them).");
            var objs = Tk.GetAll(m, a.Ids());
            var plan = new Plan();
            foreach (ModelObject o in objs)
            {
                int id = o.Identifier.ID;
                plan.Add(o, "phase", PhaseOf(o), number, null, mm => PhaseOf(Tk.Get(mm, id)));
            }
            plan.Result = new Dictionary<string, object> { ["objects"] = objs.Count, ["phase"] = number };
            plan.Execute = () =>
            {
                foreach (ModelObject o in objs) Tk.Do(() => o.SetPhase(target), $"Setting the phase of {o.Identifier.ID}");
                return plan.Result;
            };
            return plan;
        }

        static Plan PlanDelete(Model m, Args a)
        {
            var objs = Tk.GetAll(m, a.Ids());
            var plan = new Plan();
            foreach (ModelObject o in objs)
            {
                int id = o.Identifier.ID;
                // [ASSUMPTION] SelectModelObject answers null for a deleted id (Tk.Get relies on the same)
                plan.Add(o, "exists", true, false, null, mm => mm.SelectModelObject(new Tekla.Structures.Identifier(id)) != null);
            }
            plan.Warn("Tekla also deletes what depends on these objects (bolts, welds, cuts, fittings, components on them); only the objects named are listed.",
                objs.Select(o => o.Identifier.ID));
            plan.Result = new Dictionary<string, object> { ["deleted"] = objs.Count };
            plan.Execute = () =>
            {
                foreach (ModelObject o in objs) Tk.Do(() => o.Delete(), $"Deleting {o.Identifier.ID}");
                return plan.Result;
            };
            return plan;
        }
    }

    internal static class FileTools
    {
        public static void Register()
        {
            Registry.Add("save_model", "Save model", ToolKind.Write, "Save the open Tekla model.", Obj(P("comment", Str("Save comment"))),
                (m, a) =>
                {
                    var handler = new ModelHandler();
                    bool ok = a.Has("comment") ? handler.Save(a.Str("comment"), Environment.UserName) : handler.Save();
                    Tk.Check(ok, "Saving the model");
                    return new Dictionary<string, object> { ["saved"] = m.GetInfo().ModelPath };
                });

            Registry.Add("create_report", "Create report", ToolKind.Read,
                "Run a Tekla report template (e.g. Assembly_list, Part_list) for all objects or the given ids, to a file. " +
                "Without a folder in file the report goes to the model Reports folder.",
                ObjR("template,file", P("template", Str("Report template name, e.g. Part_list")), P("file", Str("Output file name or full path")),
                    Ids, P("title", Str("Title 1"))),
                (m, a) =>
                {
                    string template = a.ReqStr("template"), file = a.ReqStr("file"), title = a.Str("title", "");
                    bool ok;
                    if (a.Has("ids") && a.List("ids").Count > 0)
                    {
                        new Tekla.Structures.Model.UI.ModelObjectSelector().Select(new ArrayList(Tk.GetAll(m, a.Ids())));
                        ok = Operation.CreateReportFromSelected(template, file, title, "", "");
                    }
                    else ok = Operation.CreateReportFromAll(template, file, title, "", "");
                    Tk.Check(ok, "Creating the report");
                    string path = Path.IsPathRooted(file) ? file : Path.Combine(m.GetInfo().ModelPath ?? "", "Reports", file);
                    return new Dictionary<string, object> { ["file"] = path, ["exists"] = File.Exists(path) };
                }, writesFiles: true);

            Registry.Add("run_macro", "Run macro", ToolKind.Write,
                "Run a Tekla macro (a .cs file in the macro folders) by name. Any action Tekla can do: only for clients a person watches.",
                ObjR("name", P("name", Str("Macro file name, e.g. MyMacro.cs"))),
                (m, a) =>
                {
                    Tk.Do(() => Operation.RunMacro(a.ReqStr("name")), "Starting the macro");
                    return new Dictionary<string, object> { ["started"] = a.Str("name") };
                });
        }
    }
}
