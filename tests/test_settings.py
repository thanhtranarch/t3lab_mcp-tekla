"""MCP Connection, called MCP Settings before (bridge/t3lab_mcp_settings.py + bridge.py settings), no host app needed. Same file in every T3Lab MCP repo.

1. settings set / show: saved in <data folder>/settings.json, wrong values refused (exit 2, nothing saved).
2. A running bridge applies saved settings from its next call: tier=read hides and refuses changes (tier_denied before the
   app), experimental shows them all, deny refuses a tool (tool_denied).
3. A flag in the client's config wins over the saved settings.
4. The config snippet names this app's server and bridge.
5. Theme (T3 Lattice): auto follows <data folder>/host_theme, else Night; night / paper by hand; the Agent Bar reads the same,
   gives external AI apps orange and T3Lab Harness cyan, and never one colour to two agents.
6. Connect rows without the window: Claude Desktop + Code are one row (Connected only when both are set; a partial failure names
   the file); a row is Connected only after its file is read again; Update keeps the user's args; the footer line; the window
   title; Details (each app's state, config file and last run).
7. settings.json keeps keys this version does not know; inf / nan waits are refused.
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

    # 6. Connect rows (no window): the merged Claude row, the footer line, write then read again
    rec = lambda c, st, reason="", found=True: {"client": c, "found": found, "status": st, "reason": reason}
    both = {"claude-desktop": rec("claude-desktop", "connected"), "claude-code": rec("claude-code", "connected")}
    v = s.row_view("claude", both)
    check("Claude row: Connected only when Desktop and Code are both set", v["state"] == "connected" and v["button"] is None, v)
    half = dict(both, **{"claude-code": rec("claude-code", "stale", "Points to an old bridge path")})
    v = s.row_view("claude", half)
    check("Claude row: Desktop set, Code stale -> Update, names which", v["state"] == "update" and v["button"] == "Update" and
          "Desktop is set" in v["sub"] and "Code points to an old bridge path" in v["sub"], v)
    after = {"claude-desktop": rec("claude-desktop", "not_connected"), "claude-code": rec("claude-code", "connected")}
    acted = {"claude-desktop": {"client": "claude-desktop", "status": "skipped", "state": "needs_quit"},
             "claude-code": {"client": "claude-code", "status": "registered", "state": "connected"}}
    v = s.row_view("claude", after, acted, "connect")
    check("Claude row: one file fails -> Failed + Retry, names the file", v["state"] == "failed" and v["button"] == "Retry" and
          "Code file OK" in v["sub"] and "Desktop file not written" in v["sub"] and "quit Claude Desktop" in v["sub"], v)
    v = s.row_view("claude", dict(both, **{"claude-code": rec("claude-code", "not_connected")}))
    check("Claude row: Desktop set, Code not -> Connect, says which", v["state"] == "connect" and v["sub"] == "Desktop is set; Code is not", v)
    quit_first = {"claude-desktop": rec("claude-desktop", "needs_quit"), "claude-code": rec("claude-code", "not_connected")}
    v = s.row_view("claude", quit_first)
    check("Claude row: Claude Desktop open -> asks to quit it first", v["state"] == "connect" and "Quit Claude Desktop" in v["sub"], v)
    v = s.row_view("cursor", {"cursor": rec("cursor", "not_found", found=False)})
    check("an app not on this PC: no row (the 'Not on this PC' line)", v["state"] == "missing", v)
    v = s.row_view("cursor", {"cursor": rec("cursor", "error", "mcp.json is not valid JSON (line 3)")})
    check("a broken file: Failed + Retry with the reason", v["state"] == "failed" and "not valid JSON" in v["sub"], v)
    views = {"a": dict(state="connected"), "b": dict(state="failed"), "c": dict(state="connect"), "d": dict(state="missing")}
    check("footer: counts after Connect all", s.summary(views, ran=True) == "1 connected and checked, 1 failed, 1 not run. Restart the apps to load it.",
          s.summary(views, ran=True))
    check("footer: all connected", s.summary({"a": dict(state="connected"), "b": dict(state="connected")}) == "All 2 apps connected")
    check("footer: nothing found", "Copy config" in s.summary({"a": dict(state="missing")}))
    check("window title: MCP Connection (the add-in's button has the same name)", s.TITLE == "MCP Connection")
    recs = {"cursor": {"client": "cursor", "label": "Cursor", "status": "stale", "path": "/h/.cursor/mcp.json",
                       "reason": "Points to an old bridge path", "files": [{"path": "/h/.cursor/mcp.json", "status": "stale"}]},
            "codex": {"client": "codex", "label": "Codex (ChatGPT)", "status": "not_found", "path": "/h/.codex/config.toml"}}
    text = s.details_text(recs, {"cursor": {"client": "cursor", "status": "registered", "detail": ""}})
    check("Details: state, config file and last run of each app found; an app not on this PC left out",
          "OLD  Cursor" in text and "old bridge path" in text and "/h/.cursor/mcp.json" in text and "last run: registered" in text
          and "Codex" not in text, text)
    check("Details: nothing found says so", s.details_text({}) == "No AI app found on this PC")
    up = {"bridge": "1.1.0", "tier": "trusted", "queue_wait_s": 45,
          "instances": [{"port": 48910, "calls": 3, "queue": {"busy": False, "waiting": 1}, "authorized": True}]}
    text = s.server_text(host, up, appdata)
    check("Details: the MCP server (the old Status button): port, calls, queue, bridge, log folder",
          "running - port 48910" in text and "3 calls" in text and "1 waiting" in text and "bridge 1.1.0" in text
          and os.path.join(appdata, s.HOSTS[host]["folder"], "logs") in text, text)
    check("Details: a server not running says so", "is not running" in s.server_text(host, {"instances": []}, appdata))
    check("Details: status not read says so", "not read" in s.server_text(host, None, appdata))
    status = s.read_server(host)
    check("read_server: bridge.py status read (no {} running here)".format(host),
          isinstance(status, dict) and status.get("bridge") and not status.get("instances"), status)
    check("the Python search finds this one, register_mcp.py is found", s.register_script(host) and
          os.path.normcase(s._console(sys.executable)) in [os.path.normcase(p) for p in s.find_pythons(host)])
    check("the tier lines read as sentences", all(s.tier_line(host, t)[:1].isupper() for t in s.TIERS))
    check("the AI app list names GitHub Copilot", "GitHub Copilot" in s.AI_APPS)

    home = tempfile.mkdtemp(prefix="t3lab-home-")
    keep_env = {k: os.environ.get(k) for k in ("HOME", "LOCALAPPDATA", "T3LAB_CLAUDE_DESKTOP_RUNNING", "PATH")}
    os.environ.update(HOME=home, USERPROFILE=home, LOCALAPPDATA=os.path.join(home, "local"), T3LAB_CLAUDE_DESKTOP_RUNNING="0")
    os.environ["PATH"] = os.path.dirname(sys.executable)   # no claude CLI from this PC
    try:
        os.makedirs(os.path.join(home, ".cursor"))
        view, recs, written, why = s.connect_row(host, "cursor")
        check("Connect a row: written, then read again from the file", view["state"] == "connected" and view["sub"] == "Written and checked"
              and recs["cursor"]["status"] == "connected", (view, why))
        cfg = os.path.join(home, ".cursor", "mcp.json")
        with open(cfg, "w") as f:
            json.dump({"mcpServers": {SERVER: {"command": sys.executable, "args": ["-I", "/old/bridge.py", "--tier=read"]},
                                      "other": {"command": "x"}}}, f)
        view, recs, written, why = s.connect_row(host, "cursor")
        check("after Update the file reads back connected", s.row_view("cursor", s.check_clients(host, ["cursor"])[0])["state"] == "connected")
        with open(cfg) as f:
            data = json.load(f)
        check("Update keeps the user's args and other servers", view["state"] == "connected" and
              data["mcpServers"][SERVER]["args"][-1] == "--tier=read" and "other" in data["mcpServers"], data)
        with open(cfg, "w") as f:
            json.dump({"mcpServers": {SERVER: {"command": sys.executable, "args": ["-I", "/old/bridge.py"]}}}, f)
        before = s.row_view("cursor", s.check_clients(host, ["cursor"])[0])
        check("Check: a stale entry shows Update", before["state"] == "update" and before["button"] == "Update", before)
        view = s.connect_row(host, "cursor", before=before["state"])[0]
        check("Update: 'Updated and checked'", view["sub"] == "Updated and checked", view)
        view = s.connect_row(host, "cursor", "remove")[0]
        with open(cfg) as f:
            left = json.load(f).get("mcpServers", {})
        check("Remove: read again, the row goes back to Connect", view["state"] == "connect" and view["sub"] == "Removed and checked"
              and SERVER not in left, (view, left))
    finally:
        for k, val in keep_env.items():
            if val is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = val

    # 7. settings.json: keys this version does not know stay; inf / nan refused
    path = s.settings_file(host)
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    data["from_a_newer_version"] = {"x": 1}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    s.save(host, {"audit": True})
    with open(path, encoding="utf-8") as f:
        check("save keeps keys it does not know", json.load(f).get("from_a_newer_version") == {"x": 1})
    for bad in ("inf", "nan", "-inf"):
        try:
            s.clean({"queue_wait_s": bad})
            check("clean refuses queue_wait_s=" + bad, False)
        except ValueError:
            check("clean refuses queue_wait_s=" + bad, True)
    code, out = cli(env, "set", "queue_wait_s=inf")
    check("settings set queue_wait_s=inf: exit 2, no crash", code == 2, out)
    check("saved_at: the file's time", abs((s.saved_at(host) or 0) - os.path.getmtime(path)) < 1)

    # 8. smooth corners: a pill's corner is part-covered at the curve (anti-aliased), full inside, empty outside; a valid PNG
    cover = s.corner_cover(12.0)
    check("corner_cover: 12 x 12, empty at the very corner, full at the centre side", len(cover) == 12 and len(cover[0]) == 12
          and cover[0][0][0] == 0 and cover[11][11][0] == 1, cover[0][:3])
    edge = [a for row in cover for a, _ in row if 0 < a < 1]
    check("corner_cover: the curve has part-covered pixels", len(edge) >= 10, len(edge))
    ring = s.corner_cover(12.0, ring=True)
    check("corner_cover ring: the inner shape is inside the outer", all(b <= a for row in ring for a, b in row))
    png = s.corner_png(cover, 12, 12, True, False, (10, 10, 10), None)
    import struct as _st
    import zlib as _z
    w, h = _st.unpack(">II", png[16:24])
    idat = png[png.index(b"IDAT") + 4:png.index(b"IEND") - 8]
    raw = _z.decompress(idat)
    check("corner_png: a 12 x 12 RGBA PNG", png[:8] == b"\x89PNG\r\n\x1a\n" and (w, h) == (12, 12) and len(raw) == 12 * (1 + 12 * 4))
    check("corner_png flip_x: the transparent pixel is top right", raw[1 + 11 * 4 + 3] == 0 and raw[1 + 3] > 0)

    print("\n{} failure(s)".format(len(FAILED)))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
