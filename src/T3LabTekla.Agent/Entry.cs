using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using Tekla.Structures.Model;

namespace T3LabTekla.Agent
{
    /// <summary>
    /// T3LabTekla.exe: a small process next to Tekla Structures (the Open API is out of process). It waits for Tekla to
    /// answer, serves the bridge on the first free port of PortMin-PortMax, and exits when Tekla closes.
    ///   T3LabTekla.exe                 wait up to 30 s for Tekla, then serve
    ///   T3LabTekla.exe --wait=120      wait longer (seconds; 0 = forever)
    ///   T3LabTekla.exe --list-tools    print tools/list as JSON and exit (no Tekla needed; tools snapshot)
    /// Wire protocol 1: it writes a random token to %APPDATA%\T3LabTekla\auth_token, and every request must carry it (Auth.cs).
    /// One agent per Tekla version (a named mutex): the bridge may start it again while one already runs.
    /// </summary>
    internal static class Entry
    {
        public const string Version = "1.1.0";   // = BRIDGE_VERSION in bridge/t3lab_tekla_bridge.py
        public const int PortMin = 48930, PortMax = 48938;

#if TEKLA2023
        public const string BuildFor = "2023";
#elif TEKLA2024
        public const string BuildFor = "2024";
#elif TEKLA2026
        public const string BuildFor = "2026";
#else
        public const string BuildFor = "2025";
#endif

        public static readonly Conductor Queue = new Conductor();
        public static int Port;
        public static long CallCount;
        public static volatile bool Connected;
        public static string TeklaVersion = "";
        public static string ModelName = "";
        static Model _model;
        static readonly object Gate = new object();

        [STAThread]
        static int Main(string[] argv)
        {
            Registry.Build();
            if (argv.Contains("--list-tools"))
            {
                Console.Out.Write(Json.Write(Registry.ListJson()));
                return 0;
            }
            int waitS = 30;
            foreach (string a in argv)
                if (a.StartsWith("--wait=", StringComparison.Ordinal) && int.TryParse(a.Substring(7), out int w)) waitS = w;

            using (var mutex = new Mutex(true, @"Local\T3LabTekla.Agent." + BuildFor, out bool first))
            {
                if (!first)
                {
                    Log.Info($"agent for Tekla {BuildFor} already running");
                    return 0;
                }
                DateTime until = DateTime.UtcNow.AddSeconds(waitS);
                while (!TryConnect())
                {
                    if (waitS > 0 && DateTime.UtcNow > until)
                    {
                        Log.Info($"no Tekla Structures {BuildFor} answered in {waitS} s: exit");
                        return 2;
                    }
                    Thread.Sleep(2000);
                }
                try { Auth.Start(Auth.DefaultFile, OtherAgentRunning()); }
                catch (Exception ex)
                {
                    Log.Error("auth token not written (" + Auth.DefaultFile + "): " + ex.Message);
                    return 4;
                }
                var server = new Server(Rpc.Handle);
                try { server.Start(PortMin, PortMax); }
                catch (Exception ex)
                {
                    Log.Error(ex.Message);
                    return 3;
                }
                Port = server.Port;
                Log.Info($"agent {Version} for Tekla {TeklaVersion} on 127.0.0.1:{Port}, {Registry.Count} tools, model {ModelName}");
                int lost = 0;
                while (lost < 3)   // Tekla closed: stop, the bridge starts us again with the next Tekla
                {
                    Thread.Sleep(5000);
                    lost = TryConnect() ? 0 : lost + 1;
                }
                server.Stop();
                Auth.Stop();
                Log.Info("Tekla Structures closed: exit");
                return 0;
            }
        }

        /// <summary>An agent for another Tekla version runs (its mutex exists): it shares the token file, so keep the token.</summary>
        static bool OtherAgentRunning()
        {
            foreach (string v in new[] { "2023", "2024", "2025", "2026" })
            {
                if (v == BuildFor) continue;
                if (Mutex.TryOpenExisting(@"Local\T3LabTekla.Agent." + v, out Mutex other))
                {
                    other.Dispose();
                    return true;
                }
            }
            return false;
        }

        static bool TryConnect()
        {
            lock (Gate)
            {
                try
                {
                    if (_model == null) _model = new Model();
                    Connected = _model.GetConnectionStatus();
                    if (Connected)
                    {
                        TeklaVersion = Tekla.Structures.TeklaStructuresInfo.GetCurrentProgramVersion() ?? BuildFor;
                        ModelName = _model.GetInfo().ModelName ?? "";
                    }
                    else _model = null;
                }
                catch (Exception ex)
                {
                    Connected = false;
                    _model = null;
                    Log.Info("connect: " + ex.GetType().Name + ": " + ex.Message);
                }
                return Connected;
            }
        }

        /// <summary>The connected model, reconnecting once; a clear refusal when Tekla went away.</summary>
        public static Model RequireModel()
        {
            if (Connected && _model != null) return _model;
            if (TryConnect()) return _model;
            throw new ToolError("Tekla Structures is not answering (closed, or busy in a dialog). Nothing was run.");
        }
    }
}
