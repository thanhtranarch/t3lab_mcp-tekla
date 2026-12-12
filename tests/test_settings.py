"""MCP Settings (bridge/t3lab_mcp_settings.py + bridge.py settings), no host app needed. Same file in every T3Lab MCP repo.

1. settings set / show: saved in <data folder>/settings.json, wrong values refused (exit 2, nothing saved).
2. A running bridge applies saved settings from its next call: tier=read hides and refuses changes (tier_denied before the
   app), experimental shows them all, deny refuses a tool (tool_denied).
3. A flag in the client's config wins over the saved settings.
4. The config snippet names this app's server and bridge.
5. Theme (T3 Lattice): auto follows <data folder>/host_theme, else Night; night / paper by hand; the Agent Bar reads the same,
   gives external AI apps orange and T3Lab Harness cyan, and never one colour to two agents.
Temporary APPDATA and unused ports: the real settings are not touched.
"""

import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BRIDGE = glob.glob(os.path.join(ROOT, "bridge", "t3lab_*_bridge.py"))[0]
SETTINGS = os.path.join(ROOT, "bridge", "t3lab_mcp_settings.py")
SOURCE = open(BRIDGE, encoding="utf-8").read()
HOST = re.search(r'^HOST = "([^"]+)"', SOURCE, re.M).group(1)
PREFIX = re.search(r'"(T3LAB[A-Z]+)_TIER"', SOURCE).group(1)
EXPERIMENTAL = set(re.findall(r'"([a-z_]+)"', re.search(r"^EXPERIMENTAL = \{([^}]*)\}", SOURCE, re.M).group(1)))
SERVER = re.search(r'^SERVER_NAME = "([^"]+)"', SOURCE, re.M).group(1)
FAILED = []


def check(label, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + label + ("" if ok else "  " + str(detail)[:300]))
    if not ok:
        FAILED.append(label)


def snapshot_tools():
    with open(os.path.join(ROOT, "bridge", "tools_snapshot.json"), encoding="utf-8") as f:
        return json.load(f)["tools"]


class Client:
    def __init__(self, env, *args):
        self.proc = subprocess.Popen([sys.executable, "-I", BRIDGE] + list(args), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, env=env)
        self.next_id = 0
        self.ask("initialize", {"protocolVersion": "2025-06-18", "clientInfo": {"name": "settings-test", "version": "1"}})

    def ask(self, method, params=None):
        self.next_id += 1
        self.proc.stdin.write((json.dumps({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}}) + "\n").encode())
        self.proc.stdin.flush()
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError("bridge closed")
            msg = json.loads(line)
            if msg.get("id") == self.next_id:
                return msg.get("result")

    def names(self):
        return {t["name"] for t in self.ask("tools/list")["tools"]}

    def error_code(self, name):
        result = self.ask("tools/call", {"name": name, "arguments": {}})
        try:
            return json.loads(result["content"][0]["text"]).get("error_code")
        except (ValueError, KeyError, IndexError, TypeError):
            return None

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(10)


def cli(env, *words):
    p = subprocess.run([sys.executable, "-I", BRIDGE, "settings"] + list(words), env=env, stdout=subprocess.PIPE, timeout=60)
    try:
        return p.returncode, json.loads(p.stdout.decode("utf-8"))
    except ValueError:
        return p.returncode, p.stdout.decode("utf-8", "replace")


def main():
    appdata = tempfile.mkdtemp(prefix="t3lab-settings-")
    env = dict(os.environ, APPDATA=appdata)
    env[PREFIX + "_PORT_RANGE"] = "49990-49991"        # nothing listens there: the app is closed
    env[PREFIX + "_NO_AUTOSTART"] = "1"                # Tekla: do not start an agent
    for key in ("TIER", "DENY", "QUEUE_WAIT_S", "AUDIT"):
        env.pop(PREFIX + "_" + key, None)
    tools = snapshot_tools()
    trusted = next(t["name"] for t in tools if not (t.get("annotations") or {}).get("readOnlyHint") and t["name"] not in EXPERIMENTAL)
    reader = next(t["name"] for t in tools if (t.get("annotations") or {}).get("readOnlyHint"))
    print("host {}, write tool {}, read tool {}".format(HOST, trusted, reader))

    code, out = cli(env, "show")
    check("settings show: the defaults", code == 0 and out.get("tier") == "trusted" and out.get("queue_wait_s") == 45 and
          out.get("audit") is True and out.get("deny") == [] and out.get("theme") == "auto", out)
    code, out = cli(env, "set", "tier=superuser")
    check("settings set: a wrong tier is refused, exit 2", code == 2 and out.get("error_code") == "bad_arguments", out)
    code, out = cli(env, "set", "queue_wait_s=9999")
    check("settings set: a wait out of range is refused", code == 2, out)
    code, out = cli(env, "set", "theme=orange")
    check("settings set: a wrong theme is refused", code == 2 and "theme" in out.get("message", ""), out)
    check("nothing saved after a refusal", not any(os.path.exists(os.path.join(appdata, d, "settings.json")) for d in os.listdir(appdata)))

    c = Client(env)
    try:
        names = c.names()
        check("default tier (trusted): the write tool is listed, the code tool is not", trusted in names and not (EXPERIMENTAL & names), sorted(names)[:8])
        code, out = cli(env, "set", "tier=read", "deny=" + reader, "queue_wait_s=30", "audit=off")
        check("settings set: saved", code == 0 and out.get("tier") == "read" and out.get("deny") == [reader] and
              out.get("queue_wait_s") == 30 and out.get("audit") is False, out)
        names = c.names()
        check("tier=read applies from the next call: the write tool is hidden", trusted not in names and not (EXPERIMENTAL & names), sorted(names)[:8])
        check("tier=read: the write tool is refused before {} (tier_denied)".format(HOST), c.error_code(trusted) == "tier_denied")
        check("deny: the blocked tool is refused (tool_denied)", c.error_code(reader) == "tool_denied")
        time.sleep(1.1)   # file times on some file systems: 1 s
        code, out = cli(env, "set", "tier=experimental", "deny=")
        names = c.names()
        check("back to experimental: the write tool is listed again", code == 0 and trusted in names and EXPERIMENTAL <= names, out)
    finally:
        c.close()

    time.sleep(1.1)
    cli(env, "set", "tier=read")
    c = Client(env, "--tier=trusted")
    try:
        check("a flag in the client's config wins over the saved tier", trusted in c.names())
    finally:
        c.close()

    sys.path.insert(0, os.path.dirname(SETTINGS))
    os.environ["APPDATA"] = appdata
    import t3lab_mcp_settings as s
    s.APPDATA = appdata
    snippet = json.loads(s.config_snippet(HOST))
    entry = snippet["mcpServers"].get(SERVER) or {}
    check("config snippet: this app's server, run isolated", entry.get("args", [""])[0] == "-I" and entry.get("command"), snippet)
    host = s.host_name(HOST)
    if s.HOSTS[host]["pause"]:
        s.save(host, {"paused": True})
        check("pause: the file the bridge reads", os.path.exists(os.path.join(s.data_dir(host), "paused")))
        s.save(host, {"paused": False})
    if s.HOSTS[host]["autostart"]:
        s.save(host, {"autostart": False})
        check("start with the app off: autostart.off", os.path.exists(os.path.join(s.data_dir(host), "autostart.off")))
        s.save(host, {"autostart": True})
        check("start with the app on: no autostart.off", not os.path.exists(os.path.join(s.data_dir(host), "autostart.off")))

    # 5. theme
    check("theme auto, no app open: Night", s.resolve_theme("auto", s.host_theme(host)) == "night" and s.host_theme(host) is None)
    with open(os.path.join(s.data_dir(host), "host_theme"), "w") as f:
        f.write("light")
    check("theme auto, the app is light: Paper", s.host_theme(host) == "light" and s.resolve_theme("auto", "light") == "paper")
    check("theme auto, the app is dark: Night", s.resolve_theme("auto", "dark") == "night")
    saved = s.save(host, {"theme": "Night"})
    check("theme night by hand wins over a light app", saved["theme"] == "night" and s.resolve_theme(saved["theme"], "light") == "night", saved)
    check("both palettes have every colour the window uses", set(s.PAPER) == set(s.NIGHT) and "#EA680C" not in s.PAPER.values()
          and "#EA680C" not in s.NIGHT.values())
    import t3lab_agent_bar as bar
    bar.APPDATA = appdata
    check("Agent Bar: the saved theme (night)", bar.bar_theme(appdata) == "night")
    s.save(host, {"theme": "auto"})
    check("Agent Bar: auto follows the app (light -> paper)", bar.bar_theme(appdata) == "paper")
    os.remove(os.path.join(s.data_dir(host), "host_theme"))
    check("Agent Bar: auto, no app says: night", bar.bar_theme(appdata) == "night")
    check("agent colours: external apps orange, T3Lab Harness cyan, no name grey",
          bar.agent_style("claude-code")[1] == bar.agent_style("my-cli")[1] == bar.EXTERNAL and
          bar.agent_style("t3lab-harness")[1] == bar.HARNESS and bar.agent_style("")[1] == bar.NEUTRAL)
    feed = bar.Feed(appdata)
    now = time.time()
    for i, agent in enumerate(("claude-code", "cursor", "codex")):
        feed.add({"call": "c{}".format(i), "host": HOST, "agent": agent, "tool": "t", "kind": "read", "ts": now - 30 + i, "phase": "start"})
    rows = feed.view(None, now)["running"]
    colors = {r["agent_name"]: r["color"] for r in rows}
    check("Agent Bar: three external apps at once, three colours, the first keeps orange",
          len(set(colors.values())) == 3 and colors.get("Claude Code") == bar.EXTERNAL and bar.EXTERNAL not in
          (colors.get("Cursor"), colors.get("ChatGPT")), colors)

    print("\n{} failure(s)".format(len(FAILED)))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
