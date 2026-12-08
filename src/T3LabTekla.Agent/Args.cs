using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Tekla.Structures.Geometry3d;

namespace T3LabTekla.Agent
{
    /// <summary>An error the model should see and can fix: returned as a tool result with isError=true.</summary>
    internal sealed class ToolError : Exception
    {
        public ToolError(string message) : base(message) { }
    }

    /// <summary>Typed, case-insensitive access to a tool's JSON arguments. Tekla works in millimetres, like every tool.</summary>
    internal sealed class Args
    {
        readonly Dictionary<string, object> _d;

        public Args(object value)
        {
            _d = value is Dictionary<string, object> d
                ? new Dictionary<string, object>(d, StringComparer.OrdinalIgnoreCase)
                : new Dictionary<string, object>(StringComparer.OrdinalIgnoreCase);
        }

        public bool Has(string key) => _d.TryGetValue(key, out var v) && v != null;

        public object Raw(string key) => _d.TryGetValue(key, out var v) ? v : null;

        /// <summary>A copy of the arguments (the argument hash of review before apply).</summary>
        public Dictionary<string, object> ToDictionary() => new Dictionary<string, object>(_d, StringComparer.OrdinalIgnoreCase);

        public string Str(string key, string def = null)
        {
            var v = Raw(key);
            return v == null ? def : Convert.ToString(v, CultureInfo.InvariantCulture);
        }

        public string ReqStr(string key)
        {
            var s = Str(key);
            if (string.IsNullOrWhiteSpace(s)) throw Missing(key);
            return s;
        }

        public double Num(string key, double def) => Has(key) ? ToDouble(Raw(key), key) : def;

        public double ReqNum(string key)
        {
            if (!Has(key)) throw Missing(key);
            return ToDouble(Raw(key), key);
        }

        public int Int(string key, int def) => (int)Math.Round(Num(key, def));

        public bool Bool(string key, bool def)
        {
            var v = Raw(key);
            if (v == null) return def;
            if (v is bool b) return b;
            string s = Convert.ToString(v, CultureInfo.InvariantCulture).Trim().ToLowerInvariant();
            if (s == "true" || s == "1" || s == "yes" || s == "on") return true;
            if (s == "false" || s == "0" || s == "no" || s == "off") return false;
            throw new ToolError($"Argument '{key}' must be true or false.");
        }

        public IList List(string key)
        {
            var v = Raw(key);
            if (v == null) return null;
            if (v is IList list && !(v is string)) return list;
            return new[] { v };
        }

        public List<string> Strs(string key) =>
            (List(key) ?? new object[0]).Cast<object>().Where(o => o != null).Select(o => Convert.ToString(o, CultureInfo.InvariantCulture)).ToList();

        public List<int> Ids(string key = "ids")
        {
            var list = List(key) ?? throw Missing(key);
            var ids = new List<int>();
            foreach (var o in list) ids.Add((int)Math.Round(ToDouble(o, key)));
            if (ids.Count == 0) throw new ToolError($"'{key}' is empty.");
            return ids;
        }

        public Point Pt(string key, Point def) => Has(key) ? ToPoint(Raw(key), key) : def;

        public Point ReqPt(string key)
        {
            if (!Has(key)) throw Missing(key);
            return ToPoint(Raw(key), key);
        }

        public List<Point> Pts(string key)
        {
            var list = List(key) ?? throw Missing(key);
            var result = new List<Point>();
            for (int i = 0; i < list.Count; i++) result.Add(ToPoint(list[i], $"{key}[{i}]"));
            return result;
        }

        /// <summary>[x, y] or [x, y, z] in mm.</summary>
        public static Point ToPoint(object v, string key)
        {
            if (!(v is IList l) || v is string || l.Count < 2 || l.Count > 3)
                throw new ToolError($"'{key}' must be a point [x, y] or [x, y, z] in mm.");
            return new Point(ToDouble(l[0], key), ToDouble(l[1], key), l.Count == 3 ? ToDouble(l[2], key) : 0);
        }

        public static double ToDouble(object v, string key)
        {
            try { return Convert.ToDouble(v, CultureInfo.InvariantCulture); }
            catch (Exception) { throw new ToolError($"Argument '{key}' must be a number (got '{v}')."); }
        }

        static ToolError Missing(string key) => new ToolError($"Missing argument '{key}'.");
    }
}
