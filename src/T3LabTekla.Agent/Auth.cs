using System;
using System.Globalization;
using System.IO;
using System.Security.Cryptography;
using System.Text;

namespace T3LabTekla.Agent
{
    /// <summary>
    /// Wire protocol 1: every request line carries the agent's token as a top-level "auth" field
    /// ({"id", "method", "params", "auth"}). The token is 64 random hex characters, written to
    /// %APPDATA%\T3LabTekla\auth_token when the agent starts; only programs of the same Windows user can read it
    /// [ASSUMPTION: the default ACL of the user profile's AppData folder, not set again here].
    /// Without the right token, health answers a short record (authorized: false) and every other method the error
    /// {code: -32001, error_code: "unauthorized"}; nothing runs. docs/review-before-apply.md, "Wire protocol 1".
    /// The agents of several Tekla versions share one token file: an agent that starts while another one runs keeps the
    /// token in the file, otherwise it writes a new one. No Tekla API here (tests/preview_test runs it).
    /// </summary>
    internal static class Auth
    {
        /// <summary>The wire protocol this agent speaks (health "protocol"; none = 0, before the token).</summary>
        public const int Protocol = 1;
        /// <summary>The JSON-RPC error code of a refused request (T3Lab Harness also reads error_code "unauthorized").</summary>
        public const int UnauthorizedCode = -32001;
        public const string TokenFileName = "auth_token";

        static volatile string _token;

        /// <summary>The token this agent accepts; null until Start (then every request is refused).</summary>
        public static string Token => _token;

        /// <summary>%APPDATA%\T3LabTekla\auth_token.</summary>
        public static string DefaultFile => Path.Combine(Log.DataDir, TokenFileName);

        /// <summary>A new token: 32 random bytes as 64 lower-case hex characters.</summary>
        public static string NewToken()
        {
            var bytes = new byte[32];
            using (RandomNumberGenerator rng = RandomNumberGenerator.Create()) rng.GetBytes(bytes);
            var sb = new StringBuilder(64);
            foreach (byte b in bytes) sb.Append(b.ToString("x2", CultureInfo.InvariantCulture));
            return sb.ToString();
        }

        /// <summary>A token as this agent writes it (64 hex); anything else in the file is ignored.</summary>
        public static bool IsWellFormed(string token)
        {
            if (token == null || token.Length != 64) return false;
            foreach (char c in token)
                if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'))) return false;
            return true;
        }

        /// <summary>The token in a file, or null (missing, unreadable, malformed).</summary>
        public static string Read(string file)
        {
            try
            {
                if (!File.Exists(file)) return null;
                string t = File.ReadAllText(file).Trim();
                return IsWellFormed(t) ? t : null;
            }
            catch (Exception) { return null; }
        }

        /// <summary>
        /// Picks the token and makes sure the file holds it. keepExisting: an agent for another Tekla version is running, so
        /// the token already in the file stays (a new one would lock that agent's bridges out). Returns the token.
        /// </summary>
        public static string Start(string file, bool keepExisting)
        {
            string token = keepExisting ? Read(file) : null;
            if (token == null)
            {
                token = NewToken();
                Directory.CreateDirectory(Path.GetDirectoryName(file));
                // write next to it, then swap in, so a reader never sees half a token
                string tmp = file + "." + Guid.NewGuid().ToString("N") + ".tmp";
                File.WriteAllText(tmp, token, new UTF8Encoding(false));
                if (File.Exists(file)) File.Delete(file);
                File.Move(tmp, file);
            }
            _token = token;
            return token;
        }

        /// <summary>Stops accepting any token (the file stays: another agent may use the same token).</summary>
        public static void Stop() => _token = null;

        /// <summary>Test hook: accept exactly this token (no file).</summary>
        internal static void UseForTest(string token) => _token = token;

        /// <summary>True when the request's "auth" is the token (compared in constant time).</summary>
        public static bool Check(object presented)
        {
            string expected = _token;
            if (expected == null || !(presented is string given)) return false;
            return SameText(expected, given.Trim());
        }

        /// <summary>Constant-time comparison of two strings (the time does not tell how many characters match).</summary>
        public static bool SameText(string a, string b)
        {
            if (a == null || b == null) return false;
            int diff = a.Length ^ b.Length;
            int n = Math.Max(a.Length, b.Length);
            for (int i = 0; i < n; i++)
            {
                char x = i < a.Length ? a[i] : '\0';
                char y = i < b.Length ? b[i] : '\0';
                diff |= x ^ y;
            }
            return diff == 0;
        }
    }
}
