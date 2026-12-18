"""T3Lab Agent Bar: one window that scrolls through every action and every file of every T3Lab MCP on this PC.

    python -I t3lab_agent_bar.py            (or: python -I bridge.py bar)
    python -I t3lab_agent_bar.py --dump     print what the bar would show, as JSON (tests, AI agents)

Same file in T3Lab Revit / CAD / SketchUp / ArchiCAD / Tekla MCP (docs/agent-cursors-ui.md). Each bridge writes a start and an
end line per tool call to %APPDATA%/<data folder>/activity.jsonl (tool, file name, timing; never argument values); this
bar reads them all:
    NOW      calls running right now, per app and agent, with their seconds
    RECENT   every step, newest first (HISTORY_MAX), FEED_SHOWN rows visible, the rest scroll; filter by app
    FILES    every file the agents worked in (FILES_MAX): the open model / drawing, files opened in the background,
             exports and imports; "background" when the user does not see it in a window
The in-app bars (Revit HUD, AutoCAD palette, SketchUp dialog) show the same rows with the same words and colours
(T3Style); this one adds the apps with no bar of their own (Archicad, Tekla) and the view across apps.
MCP Connection opens that window (t3lab_mcp_settings.py next to this file) for the app the bar is filtered on, else this copy's app.
Update (t3lab_update.py) asks before it installs a newer release of that app, else reloads its MCP server.
Colours are T3 Lattice (T3Lab Harness tokens.css). The theme is the one MCP Connection saves (theme in settings.json): auto
follows the app's own theme, which its add-in writes to <data folder>/host_theme while it runs, else Night; Dark / Light
on the bar overrides it until the bar closes. Orange is an external AI app (Claude, ChatGPT, Cursor, ...), cyan is
T3Lab Harness; a second agent at the same time gets another colour.
Standard library only (tkinter), Python 3.8+.
"""

import json
import os
import re
import sys
import time

HOSTS = (("Revit", "T3LabRevit"), ("AutoCAD", "T3LabCAD"), ("SketchUp", "T3LabSketchUp"), ("Archicad", "T3LabArchicad"),
         ("Tekla", "T3LabTekla"))
NO_BAR = ("Archicad", "Tekla")   # no bar inside the app: Pause / Resume live here, as a file the bridge or agent reads
APPDATA = os.environ.get("APPDATA") or os.path.expanduser("~")
HISTORY_MAX = 500          # steps kept; older ones drop
FILES_MAX = 60             # files kept, newest first
FEED_SHOWN = 8             # RECENT rows visible before it scrolls
FILES_SHOWN = 5            # FILES rows visible before it scrolls
STALE_S = 15 * 60          # a start with no end after this long is shown as lost, not running
POLL_MS = 1000
ROW_H, FILE_H = 38, 30

# T3Style (T3Style.cs / t3style.rb), in T3 Lattice: Paper (light) and Night (dark). accent is the primary ink, not orange.
PAPER = dict(bg="#FFFFFF", card="#F5F5F5", line="#EBEBEB", text="#0A0A0A", text2="#52525B", muted="#5F5F69", faint="#7A7A84",
             accent="#0A0A0A", accent_fg="#FFFFFF", ok="#2E9A41", bad="#D93A2B", warn="#B08F00", warn_fg="#FFFFFF", track="#E3E3E3",
             raised="#EBEBEE")
NIGHT = dict(bg="#141416", card="#1B1B1E", line="#222226", text="#ECECEF", text2="#A1A1AA", muted="#8B8B95", faint="#6E6E78",
             accent="#F4F4F5", accent_fg="#0A0A0A", ok="#5ACB6A", bad="#F0503F", warn="#EFD443", warn_fg="#0A0A0A", track="#2E2E33",
             raised="#27272B")
LIGHT, DARK = PAPER, NIGHT       # the names before T3 Lattice
SIGNAL = "#EA680C"               # the logo's signal orange: the wordmark's dot only
INFO, INFO_NIGHT = "#0B9DB8", "#3FD0E8"   # a switch that is on
ACTIONS = {"create": "#2E9A41", "modify": "#2563EB", "delete": "#D93A2B", "view": "#6E4FD6", "file": "#0B9DB8", "code": "#B08F00",
           "read": "#7A7A84"}
EXTERNAL, HARNESS, NEUTRAL = "#D2681A", "#0B9DB8", "#7A7A84"
SPARE = ("#2563EB", "#6E4FD6", "#C42B7E", "#2E9A41", "#B08F00")     # never orange, red or cyan
HOST_COLORS = {"Revit": "#2E9A41", "AutoCAD": "#D93A2B", "SketchUp": "#B08F00", "Archicad": "#2563EB", "Tekla": "#6E4FD6"}

# The T3Lab wordmark (T3Style.WordmarkPath): letters in the text colour, the dot in SIGNAL; the only orange on the bar.
WM_PATH = (
           "M420 -688V-591Q420 -586 416.5 -582.5Q413 -579 408 -579H283Q278 -579 278 -574V-12Q278 -7 274.5 -3.5"
           "Q271 0 266 0H149Q144 0 140.5 -3.5Q137 -7 137 -12V-574Q137 -579 132 -579H12Q7 -579 3.5 -582.5Q0 -586 0 -591V-688"
           "Q0 -693 3.5 -696.5Q7 -700 12 -700H408Q413 -700 416.5 -696.5Q420 -693 420 -688ZM842 -222Q842 -178 838 -147"
           "Q830 -75 782.5 -33.5Q735 8 655 8Q572 8 520 -36Q468 -80 464 -153Q461 -180 461 -211Q461 -223 473 -223H590"
           "Q602 -223 602 -211Q602 -188 605 -168Q608 -142 621 -127.5Q634 -113 655 -113Q675 -113 688 -127Q701 -141 705 -165"
           "Q708 -200 708 -237Q708 -284 703 -311Q699 -334 686.5 -346.5Q674 -359 655 -359Q640 -359 625 -346"
           "Q619 -342 617 -342Q613 -342 608 -347L548 -408Q544 -412 544 -417Q544 -421 547 -425L668 -574Q670 -576 669 -578"
           "Q668 -580 665 -580H485Q480 -580 476.5 -583.5Q473 -587 473 -592V-688Q473 -693 476.5 -696.5Q480 -700 485 -700H829"
           "Q834 -700 837.5 -696.5Q841 -693 841 -688V-588Q841 -580 836 -573L724 -432Q723 -430 723 -428Q723 -426 725 -426"
           "Q769 -422 799.5 -386Q830 -350 837 -296Q842 -258 842 -222ZM912 -12V-688Q912 -693 915.5 -696.5"
           "Q919 -700 924 -700H1041Q1046 -700 1049.5 -696.5Q1053 -693 1053 -688V-126Q1053 -121 1058 -121H1268"
           "Q1273 -121 1276.5 -117.5Q1280 -114 1280 -109V-12Q1280 -7 1276.5 -3.5Q1273 0 1268 0H924Q919 0 915.5 -3.5"
           "Q912 -7 912 -12ZM1703 -355V-12Q1703 -7 1699.5 -3.5Q1696 0 1691 0H1574Q1569 0 1565.5 -3.5Q1562 -7 1562 -12V-34"
           "Q1562 -37 1560 -38Q1558 -39 1556 -36Q1523 6 1454 8Q1396 8 1353.5 -24Q1311 -56 1311 -146Q1311 -239 1362.5 -274"
           "Q1414 -309 1511 -309H1557Q1562 -309 1562 -314V-339Q1562 -366 1547.5 -383.5Q1533 -401 1511 -401"
           "Q1494 -401 1482.5 -390.5Q1471 -380 1468 -361Q1467 -349 1455 -349L1335 -350Q1323 -350 1323 -362"
           "Q1328 -435 1380 -478.5Q1432 -522 1512 -522Q1597 -522 1650 -476Q1703 -430 1703 -355ZM1562 -158V-205"
           "Q1562 -210 1557 -210H1516Q1489 -210 1472.5 -194.5Q1456 -179 1456 -152Q1456 -127 1468.5 -114Q1481 -101 1502 -101"
           "Q1525 -101 1543.5 -116.5Q1562 -132 1562 -158ZM2142 -354V-160Q2142 -81 2107 -36.5Q2072 8 2003 8Q1947 8 1913 -30"
           "Q1911 -32 1909 -31.5Q1907 -31 1907 -28V-12Q1907 -7 1903.5 -3.5Q1900 0 1895 0H1778Q1773 0 1769.5 -3.5"
           "Q1766 -7 1766 -12V-688Q1766 -693 1769.5 -696.5Q1773 -700 1778 -700H1895Q1900 -700 1903.5 -696.5"
           "Q1907 -693 1907 -688V-485Q1907 -483 1909 -483Q1913 -483 1917 -488Q1951 -522 2003 -522Q2071 -522 2106.5 -478.5"
           "Q2142 -435 2142 -354ZM1954 -401Q1936 -401 1923 -389Q1910 -377 1907 -357V-157Q1910 -137 1923 -125"
           "Q1936 -113 1954 -113Q1975 -113 1988 -129Q2001 -145 2001 -170V-344Q2001 -369 1988 -385Q1975 -401 1954 -401Z")
WM_TOP, WM_H, WM_DOT, WM_PX = -708, 716, (2544, -172, 172), 13

NIGHT_OF = {"#0B9DB8": "#3FD0E8", "#C42B7E": "#E8509E", "#B08F00": "#EFD443", "#2E9A41": "#5ACB6A", "#D2681A": "#F08A33",
            "#6E4FD6": "#9D7CF4", "#2563EB": "#4E8EF7", "#D93A2B": "#F0503F", "#7A7A84": "#8B8B94"}   # T3 Lattice data-1..8

# --------------------------------------------------------------------------- the cursor on the model (T3Style.cs / t3style.rb)
# Approved 2026-12-17 (docs/agent-cursors-ui.md §8). Screen px at 100 %. The in-app cursors (Revit, AutoCAD, SketchUp) draw
# with these numbers; cursor_layout() is the same rule set as CursorLayout.cs and T3Style.layout (Ruby), tested here.
DART_PATH = "M0,0 L13,5.2 L6.6,6.6 L5.2,13 Z"
DART = (0, 0, 13, 5.2, 6.6, 6.6, 5.2, 13)
DART_SIZE, LABEL_DX, LABEL_DY, LABEL_H, LABEL_PAD_X, CAPTION_GAP, LABEL_FONT, STATE_DOT, LABEL_GAP = 13, 14, 12, 19, 9, 6, 11, 6, 4
BOX_STROKE, BOX_PAD, BOX_FILL_ALPHA = 1.5, 4, 0x14
FULL_LABEL_MIN_PX = 48      # the element worked on is at least this big on screen: name + caption
NAME_LABEL_MIN_PX = 14      # at least this: the name only; smaller: the initial only
CLUSTER_PX, FAN_PX, STACK_GAP, STACK_MAX, FORCE_ROWS = 28, 7, 3, 3, 6
GLIDE_MS, HOP_MS, DRAW_PX_PER_MS = 650, 380, 0.9
PULSE_MS, PULSE_FROM_PX, PULSE_TO_PX, HIGHLIGHT_MS = 450, 3, 18, 700
BOX_HOLD_S, RESULT_S, IDLE_FADE_S, IDLE_OPACITY, IDLE_HIDE_S, MAX_FPS = 3.5, 2.5, 6, 0.45, 30, 30
LEVELS = ("full", "name", "initial")
# the words (T3Style.Words): sentence case, the same in every bar
HEADING, RECENT, FILES_TITLE, MORE_STEPS = "Agent Cursors", "Recent", "Files", "{} steps"
SHOW_ON_MODEL_OFF = "show_on_model.off"   # in an app's data folder: its bridge / agent shows nothing on the model


def on_canvas(color, dark_canvas):
    """A colour as it shows on the canvas: Paper value on a light canvas, its Night value on a dark one."""
    return NIGHT_OF.get(color.upper(), color) if dark_canvas else color


def pill_colors(dark_canvas):
    """The label pill, inverse to the canvas: (background, name, caption)."""
    return ("#F4F4F5", "#0A0A0A", "#52525B") if dark_canvas else ("#0A0A0A", "#ECECEF", "#A1A1AA")


def level_for(target_px):
    if target_px is None or target_px < 0 or target_px >= FULL_LABEL_MIN_PX:
        return "full"
    return "name" if target_px >= NAME_LABEL_MIN_PX else "initial"


def cursor_layout(items, view_w=0, view_h=0, chip_width=lambda text: len(text) * 6.2):
    """CursorLayout.Arrange: items = dicts with key, slot, x, y (tip, screen px), target_px (-1 = unknown) and label widths
    full_w, name_w (initial_w = LABEL_H). Sets level, in_chip, group, dart_dx, dart_dy, label_x, label_y, label_w on each
    item and returns the group chips [{x, y, w, text, keys}]."""
    ordered = sorted(items, key=lambda i: (i["slot"], i["key"]))
    for it in ordered:
        it.update(level=level_for(it.get("target_px", -1)), in_chip=False, group=-1, dart_dx=0.0, dart_dy=0.0)
        it.setdefault("initial_w", LABEL_H)
    groups = []
    for it in ordered:
        g = next((g for g in groups if ((g[0]["x"] - it["x"]) ** 2 + (g[0]["y"] - it["y"]) ** 2) ** 0.5 < CLUSTER_PX), None)
        if g is None:
            g = []
            groups.append(g)
        it["group"] = groups.index(g)
        g.append(it)

    placed, chips = [], []

    def place(x, y, w, h, force):
        right, left, below, above = x + LABEL_DX, x - LABEL_GAP - w, y + LABEL_DY, y - LABEL_GAP - h
        for lx, ly in ((right, below), (right, above), (left, below), (left, above)):
            b = (lx, ly, lx + w, ly + h)
            inside = view_w <= 0 or view_h <= 0 or (b[0] >= 0 and b[1] >= 0 and b[2] <= view_w and b[3] <= view_h)
            if inside and not any(b[0] < p[2] and p[0] < b[2] and b[1] < p[3] and p[1] < b[3] for p in placed):
                return b
        if not force:
            return None
        # nothing short fits beside the tip: the nearest free row further down or up (a leader-less list), else right-below
        for k in range(1, FORCE_ROWS + 1):
            step = k * (h + STACK_GAP)
            for lx, ly in ((right, below + step), (right, above - step), (left, below + step), (left, above - step)):
                b = (lx, ly, lx + w, ly + h)
                inside = view_w <= 0 or view_h <= 0 or (b[0] >= 0 and b[1] >= 0 and b[2] <= view_w and b[3] <= view_h)
                if inside and not any(b[0] < p[2] and p[0] < b[2] and b[1] < p[3] and p[1] < b[3] for p in placed):
                    return b
        return (right, below, right + w, below + h)

    def width(it, level):
        return it["full_w"] if level == "full" else it["name_w"] if level == "name" else it["initial_w"]

    for g in groups:
        a = g[0]
        if len(g) > 1:
            for i, it in enumerate(g):
                it["dart_dx"] = a["x"] + i * FAN_PX - it["x"]
                it["dart_dy"] = a["y"] - it["y"]
        fan = (len(g) - 1) * FAN_PX
        if len(g) == 1:
            for level in LEVELS[LEVELS.index(a["level"]):]:
                b = place(a["x"] + a["dart_dx"], a["y"] + a["dart_dy"], width(a, level), LABEL_H, level == "initial")
                if b:
                    a.update(level=level, label_x=b[0], label_y=b[1], label_w=width(a, level))
                    placed.append(b)
                    break
            continue
        if len(g) <= STACK_MAX and all(it["level"] == "full" for it in g):
            w = max(it["full_w"] for it in g)
            h = len(g) * LABEL_H + (len(g) - 1) * STACK_GAP
            b = place(a["x"] + fan, a["y"], w, h, False)
            if b:
                for i, it in enumerate(g):
                    it.update(level="full", label_x=b[0], label_y=b[1] + i * (LABEL_H + STACK_GAP), label_w=it["full_w"])
                placed.append(b)
                continue
        text = "{} agents".format(len(g))
        cw = -(-(chip_width(text) + 2 * LABEL_PAD_X + len(g) * (STATE_DOT + 2)) // 1)
        for it in g:
            it["in_chip"] = True
        b = place(a["x"] + fan, a["y"], cw, LABEL_H, True)
        placed.append(b)
        chips.append({"x": b[0], "y": b[1], "w": cw, "text": text, "keys": [it["key"] for it in g]})
    return chips


def stable_hash(s):
    h = 17
    for ch in s:
        h = (h * 31 + ord(ch)) & 0xFFFFFFFF
    return h & 0x7FFFFFFF


def agent_style(name):
    """Display name and colour of an AI app (T3Style.Agent): orange for an external app, cyan for T3Lab Harness."""
    key = (name or "").strip() or "ai"
    low = key.lower()
    if any(w in low for w in ("t3lab harness", "t3lab-harness", "t3lab_harness")):
        return "T3Lab Harness", HARNESS
    rules = ((("claude-code", "claude code"), "Claude Code"), (("claude",), "Claude"), (("cursor",), "Cursor"),
             (("codex", "openai", "chatgpt"), "ChatGPT"), (("gemini", "antigravity"), "Gemini"),
             (("copilot", "vscode", "visual studio"), "Copilot"), (("windsurf", "cascade"), "Windsurf"))
    for words, label in rules:
        if any(w in low for w in words):
            return label, EXTERNAL
    if key == "ai":
        return "AI", NEUTRAL
    return key[:16], EXTERNAL


def distinct(wanted, name, used):
    """T3Style.Distinct: the agent's own colour unless another agent has it, else the first free spare."""
    if wanted not in used:
        return wanted
    start = (stable_hash(name) + 1) % len(SPARE)
    for i in range(len(SPARE)):
        c = SPARE[(start + i) % len(SPARE)]
        if c not in used:
            return c
    return SPARE[start]


def bar_theme(appdata=APPDATA, host=None):
    """night or paper: the theme MCP Connection saved (newest settings.json of the apps, else auto); auto follows the theme the
    add-in of the app (the filtered one, else the newest) wrote to host_theme, else night."""
    def newest(name):
        best = (0.0, None)
        for h, folder in HOSTS:
            if host and h != host and name == "host_theme":
                continue
            path = os.path.join(appdata, folder, name)
            try:
                best = max(best, (os.path.getmtime(path), path))
            except OSError:
                pass
        return best[1]
    choice = "auto"
    path = newest("settings.json")
    if path:
        try:
            with open(path, "r", encoding="utf-8") as f:
                choice = str(json.load(f).get("theme", "auto")).lower()
        except (OSError, ValueError, AttributeError):
            choice = "auto"
    if choice in ("night", "paper"):
        return choice
    path = newest("host_theme")
    if path:
        try:
            with open(path, "r", encoding="utf-8") as f:
                if f.read().strip().lower() == "light":
                    return "paper"
        except OSError:
            pass
    return "night"


def ago(ts, now=None):
    s = (now or time.time()) - ts
    if s < 5:
        return "now"
    if s < 60:
        return "{} s ago".format(int(s))
    if s < 3600:
        return "{} min ago".format(int(s / 60))
    return time.strftime("%H:%M", time.localtime(ts))


# --------------------------------------------------------------------------- the data (no tkinter: tests use this)

class Feed:
    """Reads the activity files as they grow; calls[call_id] = one step."""

    def __init__(self, appdata=APPDATA):
        self.appdata = appdata
        self.offsets = {}
        self.calls = {}
        self.order = []          # call ids, oldest first
        self.cleared_at = 0.0
        self.first = True

    def paths(self):
        out = []
        for host, folder in HOSTS:
            base = os.path.join(self.appdata, folder, "activity")
            out.append((host, base + ".1.jsonl", True))     # the rotated half, read once at start
            out.append((host, base + ".jsonl", False))
        return out

    def poll(self):
        changed = False
        for host, path, rotated in self.paths():
            if rotated and not self.first:
                continue
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
            start = self.offsets.get(path, 0)
            if size < start:      # rotated: the file started again
                start = 0
            if size == start:
                continue
            try:
                with open(path, "rb") as f:
                    f.seek(start)
                    data = f.read()
            except OSError:
                continue
            end = data.rfind(b"\n") + 1      # a half-written last line waits for the next poll
            self.offsets[path] = start + end
            for raw in data[:end].splitlines():
                try:
                    entry = json.loads(raw.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    continue
                if isinstance(entry, dict) and entry.get("call"):
                    entry.setdefault("host", host)
                    self.add(entry)
                    changed = True
        self.first = False
        return changed

    def add(self, e):
        call = e["call"] + "@" + e.get("host", "")
        step = self.calls.get(call)
        if step is None:
            step = self.calls[call] = {"host": e.get("host"), "agent": e.get("agent"), "tool": e.get("tool"),
                                       "title": e.get("title") or e.get("tool"), "kind": e.get("kind") or "read",
                                       "file": e.get("file"), "path": e.get("path"), "background": e.get("background", False),
                                       "start": e.get("ts", 0.0), "end": None, "ok": None, "error_code": None, "s": None}
            self.order.append(call)
            if len(self.order) > HISTORY_MAX:
                for old in self.order[:-HISTORY_MAX]:
                    self.calls.pop(old, None)
                self.order = self.order[-HISTORY_MAX:]
        if e.get("phase") == "end":
            step.update(end=e.get("ts"), ok=e.get("ok"), error_code=e.get("error_code"), s=e.get("s"))
            if step["start"] == 0.0:
                step["start"] = e.get("ts", 0.0) - (e.get("s") or 0)

    def view(self, host=None, now=None):
        """What the bar shows: running, steps (newest first) and files, for one app or all."""
        now = now or time.time()
        steps = [self.calls[c] for c in reversed(self.order) if c in self.calls]
        steps = [s for s in steps if s["start"] >= self.cleared_at and (host is None or s["host"] == host)]
        colors = {}                      # agent name -> colour, oldest first, so a colour does not jump when a new agent comes
        for s in reversed(steps):
            name, color = agent_style(s.get("agent"))
            if name not in colors:
                colors[name] = distinct(color, name, set(colors.values()))
        running, recent = [], []
        for s in steps:
            row = dict(s)
            row["agent_name"] = agent_style(s.get("agent"))[0]
            row["color"] = colors[row["agent_name"]]
            if s["end"] is None:
                if now - s["start"] < STALE_S:
                    row["running_s"] = round(now - s["start"], 1)
                    running.append(row)
                    continue
                row["state"] = "lost"
            else:
                row["state"] = "ok" if s.get("ok") else ("busy" if (s.get("error_code") or "").endswith("_busy") else
                                                         "refused" if s.get("error_code") in ("paused_by_user", "tier_denied", "tool_denied") else "failed")
            row["ago"] = ago(s["end"] or s["start"], now)
            recent.append(row)
        files = {}
        for s in steps:
            if not s.get("file"):
                continue
            key = (s["host"], (s.get("path") or s["file"]).lower())
            f = files.get(key)
            if f is None:
                f = files[key] = {"host": s["host"], "name": s["file"], "path": s.get("path") or s["file"], "background": True,
                                  "calls": 0, "changes": 0, "agents": {}, "last": 0.0, "running": False}
            f["calls"] += 1
            f["background"] = f["background"] and bool(s.get("background"))
            if s.get("kind") not in ("read", "view") and s.get("ok"):
                f["changes"] += 1
            name = agent_style(s.get("agent"))[0]
            f["agents"][name] = colors[name]
            f["last"] = max(f["last"], s["end"] or s["start"])
            f["running"] = f["running"] or (s["end"] is None and now - s["start"] < STALE_S)
        file_rows = sorted(files.values(), key=lambda f: -f["last"])[:FILES_MAX]
        for f in file_rows:
            f["ago"] = "working" if f["running"] else ago(f["last"], now)
            f["agents"] = [{"name": n, "color": c} for n, c in f["agents"].items()]
        hosts = sorted({s["host"] for s in self.calls.values()}, key=lambda h: [x for x, _ in HOSTS].index(h) if h in dict(HOSTS) else 9)
        agents = sorted({agent_style(s.get("agent"))[0] for s in steps if now - (s["end"] or s["start"]) < 600})
        return {"hosts": hosts, "agents": agents, "running": running, "recent": recent, "files": file_rows,
                "cards": agent_cards(running, recent, agents)}


def agent_cards(running, recent, agents):
    """One card per agent seen in the last 10 minutes, the bar's top block: colour, state (the words T3Style.CursorState
    shows on the model), the step running now, calls and changes."""
    cards = {}
    for r in running + recent:
        name = r["agent_name"]
        if name not in agents and r.get("running_s") is None:
            continue
        c = cards.get(name)
        if c is None:
            c = cards[name] = {"name": name, "color": r["color"], "state": "idle", "now": None, "host": r["host"],
                               "calls": 0, "changes": 0, "error": None}
        c["calls"] += 1
        if r.get("ok") and r.get("kind") not in ("read", "view"):
            c["changes"] += 1
    for r in reversed(running):          # the oldest call still running is the one the cursor shows
        c = cards[r["agent_name"]]
        c.update(state="working", now={"kind": r.get("kind") or "read", "title": r.get("title") or r.get("tool"),
                                        "file": r.get("file"), "seconds": int(r["running_s"])}, host=r["host"])
    for r in recent:                     # newest first: the last finished step decides an agent with nothing running
        c = cards.get(r["agent_name"])
        if c is None or c["state"] != "idle" or c.get("_seen"):
            continue
        c["_seen"] = True
        c["host"] = r["host"]
        if r["state"] == "refused":
            c["state"] = "paused"
        elif r["state"] == "busy":
            c["state"] = "waiting"
        elif r["state"] in ("failed", "lost"):
            c.update(state="failed", error=r.get("error_code") or "no answer")
        elif r["ago"] in ("now",) or r["ago"].endswith(" s ago"):
            c["state"] = "thinking"
    out = sorted(cards.values(), key=lambda c: (c["state"] != "working", c["name"]))
    for c in out:
        c.pop("_seen", None)
    return out


CARD_STATE = {"working": "Working", "thinking": "Thinking", "waiting": "Waiting", "paused": "Paused by you",
              "failed": "Failed", "idle": "Idle"}


def wordmark_polygons(height, x0=0.0, y0=0.0):
    """The T3Lab wordmark (T3Style.WordmarkPath) as flat polygons for a canvas with no SVG: [(points, hole)], plus the
    dot (cx, cy, r). Curves become 6 straight pieces; a contour turning the other way from the first one is a hole
    (the counters of a and b), drawn after the letters in the background colour."""
    s = height / WM_H
    tokens = re.findall(r"[MLHVQZ]|-?\d+(?:\.\d+)?", WM_PATH)
    polys, pts, i, cmd, cx, cy = [], [], 0, None, 0.0, 0.0
    while i < len(tokens):
        t = tokens[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd == "Z":
                if pts:
                    polys.append(pts)
                pts = []
            continue
        if cmd in ("M", "L"):
            cx, cy = float(tokens[i]), float(tokens[i + 1])
            i += 2
            pts.append((cx, cy))
        elif cmd == "H":
            cx = float(tokens[i])
            i += 1
            pts.append((cx, cy))
        elif cmd == "V":
            cy = float(tokens[i])
            i += 1
            pts.append((cx, cy))
        elif cmd == "Q":
            qx, qy, ex, ey = (float(v) for v in tokens[i:i + 4])
            i += 4
            for k in range(1, 7):
                u = k / 6.0
                pts.append(((1 - u) ** 2 * cx + 2 * (1 - u) * u * qx + u * u * ex,
                            (1 - u) ** 2 * cy + 2 * (1 - u) * u * qy + u * u * ey))
            cx, cy = ex, ey
        else:
            i += 1

    def area(p):
        return sum(p[k][0] * p[(k + 1) % len(p)][1] - p[(k + 1) % len(p)][0] * p[k][1] for k in range(len(p)))
    outer = area(polys[0]) > 0 if polys else True
    flat = [([(x0 + x * s, y0 + (y - WM_TOP) * s) for x, y in p], (area(p) > 0) != outer) for p in polys]
    dot = (x0 + WM_DOT[0] * s, y0 + (WM_DOT[1] - WM_TOP) * s, WM_DOT[2] * s)
    return flat, dot


# --------------------------------------------------------------------------- the window

def run():
    import tkinter as tk
    from tkinter import font as tkfont

    feed = Feed()
    state = {"host": None, "dark": bar_theme() == "night", "dark_set": False, "top": None, "scroll": {}, "polls": 0}
    root = tk.Tk()
    root.title(HEADING)   # the caption names the bar once; the header shows only the wordmark
    root.geometry("380x760")
    root.minsize(330, 460)
    root.attributes("-topmost", True)

    def set_icon():
        """The T3Lab mark in the title bar (the bar's ink: light on Night, dark on Paper) and on a dark tile for the taskbar;
        the pictures live in t3lab_mcp_settings.py next to this file. No file, no Tk images: Tk's own icon stays."""
        state["icon_dark"] = state["dark"]
        here = os.path.dirname(os.path.abspath(__file__))
        try:
            if here not in sys.path:
                sys.path.insert(0, here)
            from t3lab_mcp_settings import ICON
            ink = "night" if state["dark"] else "paper"
            state["icons"] = [tk.PhotoImage(data="".join(ICON[k])) for k in ((ink, 16), (ink, 24), ("tile", 32), ("tile", 48))]
            root.iconphoto(True, *state["icons"])
        except (ImportError, KeyError, tk.TclError):
            pass
    set_icon()
    try:   # smooth (anti-aliased) pills and dots from t3lab_mcp_settings.py next to this file; without it, Tk's stepped shapes
        from t3lab_mcp_settings import smooth_round, WORDMARK
    except ImportError:
        smooth_round, WORDMARK = None, {}
    try:   # the ribbon icons (ink + T3Lab orange) for the pills and the heading; without them, text only
        from t3lab_mcp_settings import PILL_ICONS
    except ImportError:
        PILL_ICONS = {}

    def icon_image(name):
        """The 16 px ribbon icon name (cursors, settings, reload) in the bar's ink, or None."""
        key = (name, "night" if state["dark"] else "paper", 16)
        cache = state.setdefault("pill_icons", {})
        if key not in cache:
            try:
                cache[key] = tk.PhotoImage(data="".join(PILL_ICONS[key]))
            except (KeyError, tk.TclError):
                cache[key] = None
        return cache[key]

    corners = {}
    family = "Segoe UI" if os.name == "nt" else "Inter"
    f_base = tkfont.Font(family=family, size=9)
    f_bold = tkfont.Font(family=family, size=9, weight="bold")
    f_head = tkfont.Font(family=family, size=10, weight="bold")
    f_small = tkfont.Font(family=family, size=8)

    def P():
        return DARK if state["dark"] else LIGHT

    # the header: the wordmark, "Agent Cursors", the summary and a round close button; no orange but the wordmark's dot.
    # This is the bar of Archicad and Tekla (and SketchUp's look): the heading stays (his choice, 2026-12-18); only the
    # AutoCAD palette drops it, because its caption already says it
    header = tk.Frame(root)
    header.pack(fill="x", padx=14, pady=(12, 6))
    mark = tk.Canvas(header, width=54, height=WM_PX + 2, highlightthickness=0, bd=0)
    mark.pack(side="left")
    title = tk.Label(header, text=HEADING, font=f_head, anchor="w")
    title.pack(side="left", padx=(6, 0))
    close = tk.Canvas(header, width=22, height=22, highlightthickness=0, bd=0, cursor="hand2")
    close.pack(side="right")
    close.bind("<Button-1>", lambda e: root.destroy())
    summary = tk.Label(header, font=f_small, anchor="e")
    summary.pack(side="right", padx=(0, 8))

    def draw_header():
        p = P()
        mark.delete("all")
        data = WORDMARK.get(("night" if state["dark"] else "paper", WM_PX))
        try:     # the same anti-aliased wordmark as MCP Connection; else the drawn one
            state["wordmark"] = tk.PhotoImage(data="".join(data)) if data else None
        except tk.TclError:
            state["wordmark"] = None
        if state["wordmark"] is not None:
            mark.create_image(0, 1, image=state["wordmark"], anchor="nw")
        else:
            polys, (dx, dy, dr) = wordmark_polygons(WM_PX, 0, 1)
            for pts, hole in sorted(polys, key=lambda x: x[1]):
                mark.create_polygon([c for xy in pts for c in xy], fill=p["bg"] if hole else p["text"], outline="")
            mark.create_oval(dx - dr, dy - dr, dx + dr, dy + dr, fill=SIGNAL, outline="")
        head_icon = icon_image("cursors")   # the Agent Cursors icon of the ribbon before the heading
        if head_icon is not None:
            title.configure(image=head_icon, compound="left", text=" " + HEADING)   # the space: Tk 8.6 labels have no gap
            title.icon_ref = head_icon
        close.delete("all")
        round_rect(close, 1, 1, 21, 21, 10, fill=p["card"])
        close.create_line(8, 8, 14, 14, fill=p["text2"], width=1.4)
        close.create_line(14, 8, 8, 14, fill=p["text2"], width=1.4)

    tabs = tk.Frame(root)
    tabs.pack(fill="x", padx=14, pady=(0, 8))
    body = tk.Frame(root)
    body.pack(fill="both", expand=True, padx=14)

    def section(label):
        head = tk.Frame(body)
        head.pack(fill="x", pady=(10, 3))
        left = tk.Label(head, text=label, font=f_small, anchor="w")
        left.pack(side="left")
        right = tk.Label(head, font=f_small, anchor="e")
        right.pack(side="right")
        return head, left, right

    now_box = tk.Frame(body)            # the agent cards (was NOW)
    now_box.pack(fill="x")

    def scroller(key, rows_shown, row_h):
        outer = tk.Frame(body)
        outer.pack(fill="x")
        canvas = tk.Canvas(outer, height=rows_shown * row_h, highlightthickness=0, bd=0)
        bar = tk.Scrollbar(outer, orient="vertical", command=canvas.yview, width=8)
        inner = tk.Frame(canvas)
        canvas.create_window((0, 0), window=inner, anchor="nw", tags="inner")
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure("inner", width=e.width))
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))

        def wheel(e):
            canvas.yview_scroll(int(-e.delta / 120) if e.delta else (1 if e.num == 5 else -1), "units")
            state["scroll"][key] = canvas.canvasy(0)
        for w in (canvas, inner):
            w.bind("<Enter>", lambda e: (canvas.bind_all("<MouseWheel>", wheel), canvas.bind_all("<Button-4>", wheel),
                                         canvas.bind_all("<Button-5>", wheel)))
            w.bind("<Leave>", lambda e: (canvas.unbind_all("<MouseWheel>"), canvas.unbind_all("<Button-4>"), canvas.unbind_all("<Button-5>")))
        canvas.configure(yscrollincrement=row_h // 2)
        return outer, canvas, inner, bar

    rec_head, rec_lbl, rec_cnt = section(RECENT)
    rec_outer, rec_canvas, rec_inner, rec_bar = scroller("recent", FEED_SHOWN, ROW_H)
    fil_head, fil_lbl, fil_cnt = section(FILES_TITLE)
    fil_outer, fil_canvas, fil_inner, fil_bar = scroller("files", FILES_SHOWN, FILE_H)

    # the copyright line and the buttons are packed before the body, from the bottom up: when the window is made
    # shorter Tk takes the space from the last packed widget, so the body gives way and the buttons always show
    copy = tk.Label(root, text="© Copyright by T3Lab", font=f_small)
    copy.pack(side="bottom", anchor="w", padx=14, pady=(0, 8), before=body)
    foot = tk.Frame(root)
    foot.pack(side="bottom", fill="x", padx=14, pady=(8, 4), before=body)
    switches = tk.Frame(foot)
    switches.pack(fill="x")
    pills = tk.Frame(foot)
    pills.pack(fill="x", pady=(6, 0))
    pills2 = tk.Frame(foot)       # its own row (same order as the ribbon: MCP Connection, Update), so none is cut off at 380 px
    pills2.pack(fill="x", pady=(6, 0))
    buttons = []

    def round_rect(c, x0, y0, x1, y1, r, fill, outline=""):
        """The shape spans x0..x1, y0..y1 (as a Tk rectangle): smooth where smooth_round is there."""
        if smooth_round:
            return smooth_round(tk, corners, c, x0, y0, x1 - 1, y1 - 1, r, fill, outline, "shape")
        r = min(r, (x1 - x0) / 2, (y1 - y0) / 2)
        pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r,
               x0, y0 + r, x0, y0]
        return c.create_polygon(pts, smooth=True, fill=fill, outline=outline)

    def button(text, cmd, parent=None, icon=None):
        """A grey pill (T3Style Pill): the text on Raised, no border; icon (a ribbon icon name) before the text."""
        b = tk.Canvas(parent or pills, height=24, highlightthickness=0, bd=0, cursor="hand2")
        b.text = text
        b.icon = icon
        b.on = False
        b.bind("<Button-1>", lambda e: cmd())
        b.pack(side="left", padx=(0, 6))
        buttons.append(b)
        return b

    def paint_pill(b):
        p = P()
        img = icon_image(b.icon) if b.icon else None
        lead = 22 if img is not None else 0     # 16 px icon + 6 px gap, the text after it
        w = f_base.measure(b.text) + 26 + lead
        b.configure(width=w, bg=p["bg"])
        b.delete("all")
        round_rect(b, 0, 0, w, 24, 12, fill=p["warn"] if b.on else p["raised"], outline="")
        if img is not None:
            b.create_image(11, 12, image=img, anchor="w")
        b.create_text((w + lead) / 2, 12, text=b.text, font=f_base, fill=p["warn_fg"] if b.on else p["text"])

    def switch(text, get, cmd):
        """A switch (T3Style Switch): track 26 x 14, cyan when on, the label after it."""
        s = tk.Canvas(switches, height=20, highlightthickness=0, bd=0, cursor="hand2")
        s.text, s.get = text, get
        s.bind("<Button-1>", lambda e: cmd())
        s.pack(side="left", padx=(0, 14))
        return s

    def paint_switch(s):
        p = P()
        on = s.get()
        w = 34 + f_base.measure(s.text)
        s.configure(width=w, bg=p["bg"])
        s.delete("all")
        round_rect(s, 0, 3, 26, 17, 7, fill=(INFO_NIGHT if state["dark"] else INFO) if on else p["track"], outline="")
        kx = 19 if on else 7
        round_rect(s, kx - 5, 5, kx + 5, 15, 5, fill="#FFFFFF")
        s.create_text(33, 10, text=s.text, anchor="w", font=f_base, fill=p["text"])

    def clear():
        feed.cleared_at = time.time()
        render(force=True)

    def toggle_dark():
        state["dark"] = not state["dark"]
        state["dark_set"] = True         # the person chose: MCP Connection's theme no longer moves it until the bar closes
        render(force=True)

    pause_files = {h: os.path.join(APPDATA, folder, "paused") for h, folder in HOSTS if h in NO_BAR}
    model_files = {h: os.path.join(APPDATA, folder, SHOW_ON_MODEL_OFF) for h, folder in HOSTS if h in NO_BAR}

    def flip(path):
        try:
            if os.path.exists(path):
                os.remove(path)
            else:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                open(path, "w").close()
        except OSError:
            pass

    def toggle_pause(host):
        # an app with no bar of its own refuses AI changes (paused_by_user) while its file exists
        flip(pause_files[host])
        render(force=True)

    def show_on_model():
        return not all(os.path.exists(f) for f in model_files.values())

    def toggle_show_on_model():
        # Archicad and Tekla have no bar of their own: their bridge / agent highlights what an AI step changed unless
        # show_on_model.off exists in their data folder (docs/agent-cursors-ui.md §8)
        on = show_on_model()
        for path in model_files.values():
            if on != os.path.exists(path):
                continue
            flip(path)
        render(force=True)

    def open_settings():
        # MCP Connection of the app the bar is filtered on, else of the app this copy belongs to; its own process
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "t3lab_mcp_settings.py")
        if not os.path.isfile(script):
            return
        host_arg = ["--host=" + state["host"]] if state["host"] else []
        exe = sys.executable
        if os.name == "nt" and exe.lower().endswith("python.exe") and os.path.isfile(exe[:-10] + "pythonw.exe"):
            exe = exe[:-10] + "pythonw.exe"
        import subprocess
        subprocess.Popen([exe, "-I", script] + host_arg, close_fds=True)

    def update():
        # Update (t3lab_update.py next to this file), for the app the bar is filtered on, else this copy's: a newer release
        # asks first and installs in a console after Yes; otherwise that app's MCP server reloads
        here = os.path.dirname(os.path.abspath(__file__))
        if not os.path.isfile(os.path.join(here, "t3lab_update.py")) or state.get("updating"):
            return
        if here not in sys.path:
            sys.path.insert(0, here)
        import threading
        import webbrowser
        from tkinter import messagebox
        import t3lab_update as up
        host, box = state["host"] or up.own_host(), {}
        state["updating"] = True
        threading.Thread(target=lambda: box.update(info=up.check(host)), daemon=True).start()

        def answer():
            if "info" not in box:
                root.after(200, answer)
                return
            state["updating"] = False
            info, title = box["info"], "T3Lab {} MCP: Update".format(host)
            if info["state"] != "update":
                messagebox.showinfo(title, up.headline(info) + " " + up.reload(host)[1], parent=root)
            elif not info["installable"]:
                if messagebox.askyesno(title, up.headline(info) + "\n\n" + up.plan(info) + "\n\nOpen the release page?", parent=root):
                    webbrowser.open(info["page"])
            elif messagebox.askyesno(title, up.headline(info) + "\n\n" + up.plan(info), parent=root):
                import subprocess
                exe = sys.executable[:-11] + "python.exe" if sys.executable.lower().endswith("pythonw.exe") else sys.executable
                subprocess.Popen([exe, "-I", os.path.join(here, "t3lab_update.py"), "--host=" + host, "--install",
                                  "--expect=" + info["latest"], "--pause"], creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        answer()

    model_sw = switch("Show on model", show_on_model, toggle_show_on_model)
    dark_sw = switch("Dark", lambda: state["dark"], toggle_dark)
    pause_btns = {h: button("Pause " + h, lambda h=h: toggle_pause(h)) for h in NO_BAR}
    button("Clear", clear)
    button("MCP Connection", open_settings, pills2, icon="settings")
    button("Update", update, pills2, icon="reload")

    def open_folder(path):
        folder = os.path.dirname(path) if os.path.splitext(path)[1] else path
        if os.name == "nt" and os.path.isdir(folder):
            os.startfile(folder)  # noqa: S606 - the user's own folder, on a double click

    def clear_children(w):
        for c in w.winfo_children():
            c.destroy()

    def label(parent, text, color, font=f_base, **kw):
        return tk.Label(parent, text=text, fg=color, bg=parent["bg"], font=font, anchor="w", **kw)

    def dot(parent, color, size=6):
        c = tk.Canvas(parent, width=size + 2, height=size + 2, bg=parent["bg"], highlightthickness=0, bd=0)
        round_rect(c, 1, 1, size + 1, size + 1, size / 2.0, fill=color)
        return c

    def dart(parent, color, size=13):
        c = tk.Canvas(parent, width=size + 2, height=size + 2, bg=parent["bg"], highlightthickness=0, bd=0)
        k = size / 13.0
        c.create_polygon([1 + v * k for v in DART], fill=color, outline="")
        return c

    def tag(parent, text):
        p = P()
        return tk.Label(parent, text=text, font=f_small, fg=p["text2"], bg=p["raised"], padx=5, pady=0)

    def shade(color):
        return on_canvas(color, state["dark"])

    def agent_card(c):
        p = P()
        card = tk.Frame(now_box, bg=p["card"], padx=12, pady=9)
        card.pack(fill="x", pady=(0, 6))
        top = tk.Frame(card, bg=p["card"])
        top.pack(fill="x")
        dart(top, shade(c["color"])).pack(side="left", padx=(0, 8))
        label(top, c["name"], p["text"], f_bold).pack(side="left")
        words = CARD_STATE[c["state"]]
        if c["state"] == "working" and c["now"]:
            words += " {} s".format(c["now"]["seconds"])
        elif c["state"] == "thinking":
            words += " ···"
        tone = {"working": p["ok"], "waiting": p["warn"], "paused": p["warn"], "failed": p["bad"]}.get(c["state"])
        label(top, words, p["text2"]).pack(side="right")
        if tone:
            dot(top, tone).pack(side="right", padx=(0, 5))
        label(card, "{} calls · {} changes · {}".format(c["calls"], c["changes"], c["host"]), p["muted"],
              f_small).pack(fill="x", padx=(21, 0))
        n = c["now"]
        if n:
            line = tk.Frame(card, bg=p["card"])
            line.pack(fill="x", padx=(21, 0), pady=(4, 0))
            dot(line, shade(ACTIONS.get(n["kind"], ACTIONS["read"]))).pack(side="left", padx=(0, 6))
            label(line, n["title"], p["text"], f_bold).pack(side="left")
            if n.get("file"):
                label(line, " · " + n["file"], p["muted"], f_small).pack(side="left")
        elif c["state"] == "failed" and c.get("error"):
            label(card, "Failed: " + c["error"], p["bad"], f_small).pack(fill="x", padx=(21, 0), pady=(3, 0))

    def step_row(parent, s):
        p = P()
        row = tk.Frame(parent, bg=p["bg"], height=ROW_H)
        row.pack(fill="x")
        row.pack_propagate(False)
        lines = tk.Frame(row, bg=p["bg"])
        lines.pack(side="left", fill="both", expand=True)
        top = tk.Frame(lines, bg=p["bg"])
        top.pack(fill="x")
        mark_ = {"ok": "✓", "failed": "✕", "refused": "⏸", "busy": "–", "lost": "?"}.get(s["state"], "…")
        mcolor = p["ok"] if s["state"] == "ok" else p["bad"] if s["state"] == "failed" else p["warn"]
        label(top, mark_, mcolor, width=2).pack(side="left")
        dot(top, shade(ACTIONS.get(s.get("kind"), ACTIONS["read"]))).pack(side="left", padx=(0, 5))
        label(top, "{} · {} · {}".format(s["agent_name"], s["host"], s["ago"]), p["muted"], f_small).pack(side="right")
        label(top, s.get("title") or s.get("tool"), p["text"]).pack(side="left", fill="x", expand=True)
        bits = []
        if s.get("file"):
            bits.append(s["file"] + (" (background)" if s.get("background") else ""))
        if s.get("s") is not None:
            bits.append("{:.1f} s".format(s["s"]))
        if s["state"] not in ("ok",):
            bits.append(s.get("error_code") or ("no answer" if s["state"] == "lost" else "error"))
        label(lines, " · ".join(bits), p["muted"] if s["state"] == "ok" else mcolor, f_small).pack(fill="x", padx=(32, 0))
        if s.get("path"):
            for w in (row, lines, top):
                w.bind("<Double-Button-1>", lambda e, path=s["path"]: open_folder(path))

    def file_row(parent, f):
        p = P()
        row = tk.Frame(parent, bg=p["bg"], height=FILE_H)
        row.pack(fill="x")
        row.pack_propagate(False)
        for a in reversed(f["agents"][:4]):
            dot(row, shade(a["color"]), 7).pack(side="right", padx=(1, 0))
        label(row, "{} · {} calls · {}".format(f["host"], f["calls"], f["ago"]), p["muted"], f_small).pack(side="right", padx=(6, 4))
        name = label(row, f["name"], p["text"], f_bold if not f["background"] else f_base)
        name.pack(side="left")
        if f["background"]:
            tag(row, "background").pack(side="left", padx=(6, 0))
        for w in (row, name):
            w.bind("<Double-Button-1>", lambda e, path=f["path"]: open_folder(path))

    def keep_scroll(key, canvas, shift_px):
        """Rows the person scrolled back to stay in view when new rows land on top."""
        y = state["scroll"].get(key, 0)
        root.update_idletasks()
        total = max(1, canvas.bbox("all")[3] if canvas.bbox("all") else 1)
        if y > 0:
            y += shift_px
            state["scroll"][key] = y
            canvas.yview_moveto(y / total)
        else:
            canvas.yview_moveto(0)

    last = {"sig": None, "cards": None}

    def render(force=False):
        p = P()
        v = feed.view(state["host"])
        sig = json.dumps([state["host"], state["dark"], [(r.get("start"), r.get("end"), r.get("running_s") is not None) for r in v["recent"][:3]],
                          len(v["recent"]), len(v["files"]), [r["start"] for r in v["running"]], int(time.time() / 10)])
        for w in (root, header, title, summary, tabs, body, now_box, rec_head, rec_lbl, rec_cnt, rec_outer,
                  rec_canvas, rec_inner, fil_head, fil_lbl, fil_cnt, fil_outer, fil_canvas, fil_inner, foot, switches, pills, pills2,
                  copy, mark, close):
            w.configure(bg=p["bg"])
        for w in (rec_lbl, fil_lbl, rec_cnt, fil_cnt, summary):
            w.configure(fg=p["muted"])
        title.configure(fg=p["text"])
        copy.configure(fg=p["faint"])
        if state.get("icon_dark") != state["dark"]:
            set_icon()
        draw_header()
        present = [h for h in NO_BAR if h in v["hosts"]]
        for host, pause_btn in pause_btns.items():
            paused = os.path.exists(pause_files[host])
            pause_btn.text = ("Resume " if paused else "Pause ") + host
            pause_btn.on = paused
            if host in v["hosts"] or paused:
                pause_btn.pack(side="left", padx=(0, 6))
            else:
                pause_btn.pack_forget()
        for b in buttons:
            paint_pill(b)
        if present or not show_on_model():
            model_sw.pack(side="left", padx=(0, 14), before=dark_sw)
        else:
            model_sw.pack_forget()       # only Archicad / Tekla read it; the in-app bars have their own
        model_sw.text = "Show on model" + (" ({})".format(", ".join(present)) if present else "")
        for s in (model_sw, dark_sw):
            paint_switch(s)
        working = bool(v["running"])
        summary.configure(text="{} · {}".format("{} agent{}".format(len(v["agents"]), "" if len(v["agents"]) == 1 else "s"),
                                                 "Working" if working else "Idle") if v["agents"] else "")

        clear_children(tabs)
        for name in [None] + v["hosts"]:
            on = state["host"] == name
            b = tk.Label(tabs, text=name or "All", font=f_small, padx=9, pady=2, cursor="hand2",
                         bg=p["accent"] if on else p["raised"], fg=p["accent_fg"] if on else p["text"])
            b.pack(side="left", padx=(0, 4))
            b.bind("<Button-1>", lambda e, n=name: (state.update(host=n, top=None), state["scroll"].clear(), render(force=True)))

        cards_sig = json.dumps([state["dark"], v["cards"]])
        if cards_sig != last["cards"] or force:
            last["cards"] = cards_sig
            clear_children(now_box)
            if not v["cards"]:
                label(now_box, "Nothing running." if v["recent"] else
                      "When Claude, ChatGPT, Cursor or another AI app works in Revit, AutoCAD, SketchUp, Archicad or Tekla "
                      "through T3Lab MCP, each step shows here.", p["muted"], f_small, wraplength=296, justify="left").pack(fill="x")
            for c in v["cards"][:4]:
                agent_card(c)

        if sig == last["sig"] and not force:
            return
        last["sig"] = sig
        top = v["recent"][0]["start"] if v["recent"] else None
        shift = 0
        if state["top"] is not None:
            shift = sum(1 for r in v["recent"] if r["start"] > state["top"])
        state["top"] = top
        clear_children(rec_inner)
        rec_cnt.configure(text=MORE_STEPS.format(len(v["recent"])) if v["recent"] else "")
        if not v["recent"]:
            label(rec_inner, "Nothing yet.", p["muted"]).pack(fill="x")
        for s in v["recent"]:
            step_row(rec_inner, s)
        keep_scroll("recent", rec_canvas, shift * ROW_H)
        clear_children(fil_inner)
        fil_cnt.configure(text=str(len(v["files"])) if v["files"] else "")
        if not v["files"]:
            label(fil_inner, "No file yet.", p["muted"]).pack(fill="x")
        for f in v["files"]:
            file_row(fil_inner, f)
        keep_scroll("files", fil_canvas, 0)

    def tick():
        try:
            feed.poll()
            state["polls"] += 1
            if not state["dark_set"] and state["polls"] % 5 == 0:     # MCP Connection or the app changed its theme
                state["dark"] = bar_theme(host=state["host"]) == "night"
            render()
        except Exception as ex:  # the bar must never die on one bad line
            sys.stderr.write("agent bar: {!r}\n".format(ex))
        root.after(POLL_MS, tick)

    tick()
    root.mainloop()


def main():
    if "--dump" in sys.argv:
        feed = Feed()
        feed.poll()
        host = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--host=")), None)
        print(json.dumps(dict(feed.view(host), theme=bar_theme(host=host)), ensure_ascii=False, indent=1))
        return 0
    run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
