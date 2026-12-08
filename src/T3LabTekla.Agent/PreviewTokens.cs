using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Security.Cryptography;
using System.Text;

namespace T3LabTekla.Agent
{
    /// <summary>
    /// Review before apply, the part without the Tekla Open API (tests/preview_test runs it anywhere): the canonical hash of
    /// a call's arguments, the fingerprint of the objects a call touches, the store of preview tokens and the verify check.
    /// A dry run of a write tool issues a token bound to the tool, the hash of its arguments, the model and the fingerprint;
    /// the apply call redeems it once, before it expires, and only while all four still match.
    /// Same code as src/T3LabRevit.Core/PreviewTokens.cs in t3lab_mcp-revit (R01), with a fingerprint in place of Revit's
    /// change counter. docs/review-before-apply.md has the contract.
    /// </summary>
    internal static class ArgsHash
    {
        /// <summary>Arguments the token does not cover: the preview switches and the bridge's instance pin (the model is bound on its own).</summary>
        public static readonly string[] Ignored = { "dry_run", "preview_token", "tekla_port" };

        /// <summary>SHA-256 (hex) of the canonical JSON of the arguments without the ignored ones.</summary>
        public static string Of(IDictionary<string, object> args) => Sha256Hex(Canonical(args));

        /// <summary>
        /// Canonical JSON: object keys lower-cased (tool arguments are case-insensitive) and sorted ordinally, null members
        /// left out, numbers written the same whatever their CLR type (1 and 1.0 match; the text "1" stays apart from the number 1).
        /// </summary>
        public static string Canonical(IDictionary<string, object> args)
        {
            var sb = new StringBuilder();
            var top = new Dictionary<string, object>(StringComparer.Ordinal);
            if (args != null)
                foreach (KeyValuePair<string, object> kv in args)
                    if (!Ignored.Contains(kv.Key, StringComparer.OrdinalIgnoreCase)) top[kv.Key] = kv.Value;
            Write(sb, top);
            return sb.ToString();
        }

        /// <summary>One value in the canonical spelling (numbers, text, lists, objects), to compare two values.</summary>
        public static string Value(object v)
        {
            var sb = new StringBuilder();
            Write(sb, v);
            return sb.ToString();
        }

        static void Write(StringBuilder sb, object v)
        {
            switch (v)
            {
                case null: sb.Append("null"); return;
                case string s: Str(sb, s); return;
                case bool b: sb.Append(b ? "true" : "false"); return;
                case IDictionary<string, object> d:
                {
                    var keys = new SortedDictionary<string, object>(StringComparer.Ordinal);
                    foreach (KeyValuePair<string, object> kv in d)
                        if (kv.Value != null) keys[kv.Key.ToLowerInvariant()] = kv.Value;
                    sb.Append('{');
                    bool first = true;
                    foreach (KeyValuePair<string, object> kv in keys)
                    {
                        if (!first) sb.Append(',');
                        first = false;
                        Str(sb, kv.Key);
                        sb.Append(':');
                        Write(sb, kv.Value);
                    }
                    sb.Append('}');
                    return;
                }
                case IEnumerable list:
                {
                    sb.Append('[');
                    bool first = true;
                    foreach (object item in list)
                    {
                        if (!first) sb.Append(',');
                        first = false;
                        Write(sb, item);
                    }
                    sb.Append(']');
                    return;
                }
            }
            if (v is byte || v is sbyte || v is short || v is ushort || v is int || v is uint || v is long || v is ulong || v is decimal ||
                v is float || v is double)
            {
                sb.Append(Number(v));
                return;
            }
            Str(sb, Convert.ToString(v, CultureInfo.InvariantCulture));
        }

        /// <summary>A number in one spelling: integers as integers, others as decimal without trailing zeros (1.50 and 1.5 match).</summary>
        static string Number(object v)
        {
            if (v is double d && (double.IsNaN(d) || double.IsInfinity(d))) return d.ToString("R", CultureInfo.InvariantCulture);
            if (v is float f && (float.IsNaN(f) || float.IsInfinity(f))) return f.ToString("R", CultureInfo.InvariantCulture);
            decimal m;
            try { m = Convert.ToDecimal(v, CultureInfo.InvariantCulture); }
            catch (OverflowException) { return Convert.ToDouble(v, CultureInfo.InvariantCulture).ToString("R", CultureInfo.InvariantCulture); }
            string s = m.ToString(CultureInfo.InvariantCulture);
            if (s.IndexOf('.') >= 0) s = s.TrimEnd('0').TrimEnd('.');
            return s == "-0" ? "0" : s;
        }

        static void Str(StringBuilder sb, string s)
        {
            sb.Append('"');
            foreach (char c in s)
            {
                if (c == '"' || c == '\\') sb.Append('\\').Append(c);
                else if (c < 0x20) sb.Append("\\u").Append(((int)c).ToString("x4", CultureInfo.InvariantCulture));
                else sb.Append(c);
            }
            sb.Append('"');
        }

        public static string Sha256Hex(string text)
        {
            using (SHA256 sha = SHA256.Create())
                return Hex(sha.ComputeHash(Encoding.UTF8.GetBytes(text)));
        }

        public static string Hex(byte[] bytes)
        {
            var sb = new StringBuilder(bytes.Length * 2);
            foreach (byte b in bytes) sb.Append(b.ToString("x2", CultureInfo.InvariantCulture));
            return sb.ToString();
        }
    }

    /// <summary>
    /// The state of a model as one call sees it, where Tekla gives no change counter we can rely on (K.3 rule 7 of the
    /// T3Lab Harness design): SHA-256 of the model key and the "before" value of every field of every object the call
    /// touches. Read at the dry run and again at apply; any difference means the touched objects changed in between.
    /// It does not see changes to other objects (the answer says "checked: the objects this change touches").
    /// </summary>
    internal static class Fingerprint
    {
        /// <summary>items: (object id, field, before value); order does not matter, an object read twice counts once.</summary>
        public static string Of(string docKey, IEnumerable<KeyValuePair<string, object>> items)
        {
            var lines = new SortedSet<string>(StringComparer.Ordinal);
            if (items != null)
                foreach (KeyValuePair<string, object> kv in items)
                    lines.Add(kv.Key + "\u0001" + ArgsHash.Value(kv.Value));
            var sb = new StringBuilder();
            sb.Append((docKey ?? "").ToLowerInvariant()).Append('\n');
            foreach (string l in lines) sb.Append(l).Append('\n');
            return ArgsHash.Sha256Hex(sb.ToString());
        }

        /// <summary>The key of one field of one object, for Of.</summary>
        public static string Key(string id, string field) => (id ?? "") + "\u0001" + (field ?? "");
    }

    /// <summary>
    /// The read-back check after an apply (K.3 rule 10): each changed field read again and compared with the previewed
    /// "after". verified = all match, partial = some did not land, not_checked = nothing could be read.
    /// </summary>
    internal sealed class VerifyCheck
    {
        public const int MaxMismatched = 200;
        int _checked, _matched, _unread, _mismatchedTotal;
        readonly List<object> _mismatched = new List<object>();

        /// <summary>One field: what the preview said it would become, and what the model holds now (readOk false = could not read).</summary>
        public void Add(string id, string field, object expected, object actual, bool readOk)
        {
            if (!readOk)
            {
                _unread++;
                return;
            }
            _checked++;
            if (ArgsHash.Value(expected) == ArgsHash.Value(actual))
            {
                _matched++;
                return;
            }
            _mismatchedTotal++;
            if (_mismatched.Count < MaxMismatched)
                _mismatched.Add(new Dictionary<string, object> { ["id"] = id, ["field"] = field, ["expected"] = expected, ["actual"] = actual });
        }

        public string Outcome => _checked == 0 ? "not_checked" : (_mismatchedTotal == 0 && _unread == 0 ? "verified" : "partial");

        public Dictionary<string, object> ToJson() => new Dictionary<string, object>
        {
            ["checked"] = _checked,
            ["matched"] = _matched,
            ["mismatched"] = _mismatched,
            ["mismatched_total"] = _mismatchedTotal,
            ["unread"] = _unread,
            ["outcome"] = Outcome,
        };
    }

    /// <summary>Why a preview_token was refused (the "reason" of the stale_preview refusal).</summary>
    internal enum PreviewRefusal
    {
        None,
        /// <summary>Not a token this agent issued (wrong shape, or Tekla / the agent restarted since).</summary>
        Unknown,
        Expired,
        /// <summary>Single use: already applied, or refused once.</summary>
        Used,
        ToolMismatch,
        ArgumentsChanged,
        DocumentMismatch,
        DocumentChanged,
    }

    /// <summary>What a dry run stored with its token: what it was for, and the change list to give back on apply.</summary>
    internal sealed class PreviewTicket
    {
        public string Token, Tool, ArgsHash, DocKey, DocTitle, DocState;   // DocState: the fingerprint
        public DateTime ExpiresUtc;
        /// <summary>What the dry run worked out (opaque here; Preview.cs fills and reads it).</summary>
        public object Payload;
    }

    /// <summary>Tokens issued by dry runs: opaque ("pv1:" + 64 hex, random), single use, short-lived, kept in the agent's memory only.</summary>
    internal sealed class PreviewTokens
    {
        public const string Prefix = "pv1:";
        /// <summary>How long a preview can be applied: long enough to review a change list, short enough to stay current.</summary>
        public static readonly TimeSpan DefaultTtl = TimeSpan.FromMinutes(15);
        public const int DefaultCapacity = 200;

        readonly object _gate = new object();
        readonly Dictionary<string, PreviewTicket> _live = new Dictionary<string, PreviewTicket>(StringComparer.Ordinal);
        readonly LinkedList<string> _order = new LinkedList<string>();
        /// <summary>Tokens redeemed, refused or expired recently, so a second try says why rather than "unknown".</summary>
        readonly Dictionary<string, PreviewRefusal> _spent = new Dictionary<string, PreviewRefusal>(StringComparer.Ordinal);
        readonly Queue<string> _spentOrder = new Queue<string>();
        readonly Func<DateTime> _now;

        public TimeSpan Ttl { get; }
        public int Capacity { get; }

        public PreviewTokens(TimeSpan? ttl = null, int capacity = DefaultCapacity, Func<DateTime> utcNow = null)
        {
            Ttl = ttl ?? DefaultTtl;
            Capacity = Math.Max(1, capacity);
            _now = utcNow ?? (() => DateTime.UtcNow);
        }

        public int Count
        {
            get { lock (_gate) return _live.Count; }
        }

        /// <summary>A new token for this tool, argument hash, model and fingerprint. The oldest token goes when the store is full.</summary>
        public PreviewTicket Issue(string tool, string argsHash, string docKey, string docTitle, string docState, object payload)
        {
            var bytes = new byte[32];
            using (RandomNumberGenerator rng = RandomNumberGenerator.Create()) rng.GetBytes(bytes);
            var t = new PreviewTicket
            {
                Token = Prefix + ArgsHash.Hex(bytes),
                Tool = tool, ArgsHash = argsHash, DocKey = docKey, DocTitle = docTitle, DocState = docState,
                ExpiresUtc = _now() + Ttl, Payload = payload,
            };
            lock (_gate)
            {
                Sweep();
                while (_live.Count >= Capacity && _order.First != null)
                {
                    _live.Remove(_order.First.Value);
                    _order.RemoveFirst();
                }
                _live[t.Token] = t;
                _order.AddLast(t.Token);
            }
            return t;
        }

        /// <summary>
        /// Redeems a token for an apply call. Whatever the outcome the token is spent: a refused apply needs a new dry run.
        /// Returns None and the ticket when tool, arguments, model and fingerprint all match and it has not expired.
        /// </summary>
        public PreviewRefusal Redeem(string token, string tool, string argsHash, string docKey, string docState, out PreviewTicket ticket)
        {
            ticket = null;
            if (string.IsNullOrEmpty(token)) return PreviewRefusal.Unknown;
            lock (_gate)
            {
                if (!_live.TryGetValue(token, out PreviewTicket t))
                    return _spent.TryGetValue(token, out PreviewRefusal why) ? why : PreviewRefusal.Unknown;
                _live.Remove(token);
                _order.Remove(token);
                Spend(token, PreviewRefusal.Used);
                ticket = t;
                if (_now() > t.ExpiresUtc) return PreviewRefusal.Expired;
                if (!string.Equals(t.Tool, tool, StringComparison.Ordinal)) return PreviewRefusal.ToolMismatch;
                if (!string.Equals(t.DocKey, docKey, StringComparison.OrdinalIgnoreCase)) return PreviewRefusal.DocumentMismatch;
                if (!string.Equals(t.ArgsHash, argsHash, StringComparison.Ordinal)) return PreviewRefusal.ArgumentsChanged;
                if (!string.Equals(t.DocState, docState, StringComparison.Ordinal)) return PreviewRefusal.DocumentChanged;
                return PreviewRefusal.None;
            }
        }

        /// <summary>Drops every token of a model (another model opened): a later apply hears model_changed.</summary>
        public void ForgetDocument(string docKey)
        {
            lock (_gate)
            {
                foreach (string k in _live.Where(kv => string.Equals(kv.Value.DocKey, docKey, StringComparison.OrdinalIgnoreCase)).Select(kv => kv.Key).ToList())
                {
                    _live.Remove(k);
                    _order.Remove(k);
                    Spend(k, PreviewRefusal.DocumentChanged);
                }
            }
        }

        void Sweep()
        {
            DateTime now = _now();
            foreach (string k in _live.Where(kv => now > kv.Value.ExpiresUtc).Select(kv => kv.Key).ToList())
            {
                _live.Remove(k);
                _order.Remove(k);
                Spend(k, PreviewRefusal.Expired);
            }
        }

        void Spend(string token, PreviewRefusal why)
        {
            if (_spent.ContainsKey(token)) return;
            _spent[token] = why;
            _spentOrder.Enqueue(token);
            while (_spentOrder.Count > Capacity * 4) _spent.Remove(_spentOrder.Dequeue());
        }

        /// <summary>The words of the "reason" field.</summary>
        public static string Reason(PreviewRefusal r)
        {
            switch (r)
            {
                case PreviewRefusal.Unknown: return "unknown_token";
                case PreviewRefusal.Expired: return "expired";
                case PreviewRefusal.Used: return "already_used";
                case PreviewRefusal.ToolMismatch: return "other_tool";
                case PreviewRefusal.ArgumentsChanged: return "arguments_changed";
                case PreviewRefusal.DocumentMismatch: return "other_document";
                case PreviewRefusal.DocumentChanged: return "model_changed";
                default: return "ok";
            }
        }
    }
}
