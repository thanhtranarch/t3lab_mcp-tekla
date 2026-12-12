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
Settings opens MCP Settings (t3lab_mcp_settings.py next to this file) for the app the bar is filtered on, else this copy's app.
Colours are T3 Lattice (T3Lab Harness tokens.css). The theme is the one MCP Settings saves (theme in settings.json): auto
follows the app's own theme, which its add-in writes to <data folder>/host_theme while it runs, else Night; Dark / Light
on the bar overrides it until the bar closes. Orange is an external AI app (Claude, ChatGPT, Cursor, ...), cyan is
T3Lab Harness; a second agent at the same time gets another colour.
Standard library only (tkinter), Python 3.8+.
"""

import json
import os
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
             accent="#0A0A0A", accent_fg="#FFFFFF", ok="#2E9A41", bad="#D93A2B", warn="#B08F00", warn_fg="#FFFFFF", track="#E3E3E3")
NIGHT = dict(bg="#141416", card="#1B1B1E", line="#222226", text="#ECECEF", text2="#A1A1AA", muted="#8B8B95", faint="#6E6E78",
             accent="#F4F4F5", accent_fg="#0A0A0A", ok="#5ACB6A", bad="#F0503F", warn="#EFD443", warn_fg="#0A0A0A", track="#2E2E33")
LIGHT, DARK = PAPER, NIGHT       # the names before T3 Lattice
SIGNAL = "#EA680C"               # the logo's signal orange: the dot before the title only
ACTIONS = {"create": "#2E9A41", "modify": "#2563EB", "delete": "#D93A2B", "view": "#6E4FD6", "file": "#0B9DB8", "code": "#B08F00",
           "read": "#7A7A84"}
EXTERNAL, HARNESS, NEUTRAL = "#D2681A", "#0B9DB8", "#7A7A84"
SPARE = ("#2563EB", "#6E4FD6", "#C42B7E", "#2E9A41", "#B08F00")     # never orange, red or cyan
HOST_COLORS = {"Revit": "#2E9A41", "AutoCAD": "#D93A2B", "SketchUp": "#B08F00", "Archicad": "#2563EB", "Tekla": "#6E4FD6"}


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
    """night or paper: the theme MCP Settings saved (newest settings.json of the apps, else auto); auto follows the theme the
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
        return {"hosts": hosts, "agents": agents, "running": running, "recent": recent, "files": file_rows}


# --------------------------------------------------------------------------- the window

def run():
    import tkinter as tk
    from tkinter import font as tkfont

    feed = Feed()
    state = {"host": None, "dark": bar_theme() == "night", "dark_set": False, "top": None, "scroll": {}, "polls": 0}
    root = tk.Tk()
    root.title("T3Lab Agent Bar")
    root.geometry("380x720")
    root.minsize(320, 420)
    root.attributes("-topmost", True)
    f_base = tkfont.Font(family="Segoe UI", size=9)
    f_bold = tkfont.Font(family="Segoe UI", size=9, weight="bold")
    f_small = tkfont.Font(family="Segoe UI", size=8)

    def P():
        return DARK if state["dark"] else LIGHT

    header = tk.Frame(root)
    header.pack(fill="x", padx=12, pady=(10, 4))
    dot = tk.Label(header, text="●", font=f_bold, fg=SIGNAL)
    dot.pack(side="left")
    title = tk.Label(header, text=" T3Lab Agent Bar", font=f_bold, anchor="w")
    title.pack(side="left")
    summary = tk.Label(header, font=f_small, anchor="e")
    summary.pack(side="right")
    tabs = tk.Frame(root)
    tabs.pack(fill="x", padx=12, pady=(0, 6))
    body = tk.Frame(root)
    body.pack(fill="both", expand=True, padx=12)

    def section(label):
        head = tk.Frame(body)
        head.pack(fill="x", pady=(6, 2))
        left = tk.Label(head, text=label, font=f_small, anchor="w")
        left.pack(side="left")
        right = tk.Label(head, font=f_small, anchor="e")
        right.pack(side="right")
        return head, left, right

    now_head, now_lbl, now_cnt = section("NOW")
    now_box = tk.Frame(body)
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

    rec_head, rec_lbl, rec_cnt = section("RECENT")
    rec_outer, rec_canvas, rec_inner, rec_bar = scroller("recent", FEED_SHOWN, ROW_H)
    fil_head, fil_lbl, fil_cnt = section("FILES")
    fil_outer, fil_canvas, fil_inner, fil_bar = scroller("files", FILES_SHOWN, FILE_H)

    foot = tk.Frame(root)
    foot.pack(fill="x", padx=12, pady=(6, 8))
    copy = tk.Label(foot, text="© Copyright by T3Lab", font=f_small)
    copy.pack(side="left")
    buttons = []

    def button(text, cmd):
        b = tk.Button(foot, text=text, command=cmd, font=f_small, relief="flat", bd=1, padx=8, pady=1, cursor="hand2")
        b.pack(side="right", padx=(4, 0))
        buttons.append(b)
        return b

    def clear():
        feed.cleared_at = time.time()
        render(force=True)

    def toggle_dark():
        state["dark"] = not state["dark"]
        state["dark_set"] = True         # the person chose: MCP Settings' theme no longer moves it until the bar closes
        render(force=True)

    pause_files = {h: os.path.join(APPDATA, folder, "paused") for h, folder in HOSTS if h in NO_BAR}

    def toggle_pause(host):
        # an app with no bar of its own refuses AI changes (paused_by_user) while its file exists
        pause_file = pause_files[host]
        try:
            if os.path.exists(pause_file):
                os.remove(pause_file)
            else:
                os.makedirs(os.path.dirname(pause_file), exist_ok=True)
                open(pause_file, "w").close()
        except OSError:
            pass
        render(force=True)

    def open_settings():
        # MCP Settings of the app the bar is filtered on, else of the app this copy belongs to; its own process
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "t3lab_mcp_settings.py")
        if not os.path.isfile(script):
            return
        host_arg = ["--host=" + state["host"]] if state["host"] else []
        exe = sys.executable
        if os.name == "nt" and exe.lower().endswith("python.exe") and os.path.isfile(exe[:-10] + "pythonw.exe"):
            exe = exe[:-10] + "pythonw.exe"
        import subprocess
        subprocess.Popen([exe, "-I", script] + host_arg, close_fds=True)

    button("Settings", open_settings)
    button("Clear", clear)
    dark_btn = button("Dark", toggle_dark)
    pause_btns = {h: button("Pause " + h, lambda h=h: toggle_pause(h)) for h in NO_BAR}

    def open_folder(path):
        folder = os.path.dirname(path) if os.path.splitext(path)[1] else path
        if os.name == "nt" and os.path.isdir(folder):
            os.startfile(folder)  # noqa: S606 - the user's own folder, on a double click

    def clear_children(w):
        for c in w.winfo_children():
            c.destroy()

    def label(parent, text, color, font=f_base, **kw):
        return tk.Label(parent, text=text, fg=color, bg=parent["bg"], font=font, anchor="w", **kw)

    def step_row(parent, s):
        p = P()
        row = tk.Frame(parent, bg=p["bg"], height=ROW_H)
        row.pack(fill="x")
        row.pack_propagate(False)
        tk.Frame(row, bg=ACTIONS.get(s.get("kind"), ACTIONS["read"]), width=3).pack(side="left", fill="y", pady=2, padx=(0, 6))
        lines = tk.Frame(row, bg=p["bg"])
        lines.pack(side="left", fill="both", expand=True)
        top = tk.Frame(lines, bg=p["bg"])
        top.pack(fill="x")
        mark = {"ok": "✓", "failed": "✕", "refused": "⏸", "busy": "–", "lost": "?"}.get(s["state"], "…")
        mcolor = p["ok"] if s["state"] == "ok" else p["bad"] if s["state"] == "failed" else p["warn"]
        label(top, mark, mcolor).pack(side="left")
        label(top, "{} · {} · {}".format(s["agent_name"], s["host"], s["ago"]), p["muted"], f_small).pack(side="right")
        label(top, s.get("title") or s.get("tool"), p["text"]).pack(side="left", fill="x", expand=True)
        bits = []
        if s.get("file"):
            bits.append(s["file"] + (" (background)" if s.get("background") else ""))
        if s.get("s") is not None:
            bits.append("{:.1f} s".format(s["s"]))
        if s["state"] not in ("ok",):
            bits.append(s.get("error_code") or ("no answer" if s["state"] == "lost" else "error"))
        label(lines, " · ".join(bits), p["muted"] if s["state"] == "ok" else mcolor, f_small).pack(fill="x", padx=(14, 0))
        if s.get("path"):
            for w in (row, lines, top):
                w.bind("<Double-Button-1>", lambda e, path=s["path"]: open_folder(path))

    def file_row(parent, f):
        p = P()
        row = tk.Frame(parent, bg=p["bg"], height=FILE_H)
        row.pack(fill="x")
        row.pack_propagate(False)
        tk.Frame(row, bg=HOST_COLORS.get(f["host"], p["muted"]), width=3).pack(side="left", fill="y", pady=4, padx=(0, 6))
        for a in f["agents"][:4]:
            tk.Label(row, text="●", fg=a["color"], bg=p["bg"], font=f_small).pack(side="right")
        label(row, "{} · {} calls · {}".format(f["host"], f["calls"], f["ago"]), p["muted"], f_small).pack(side="right", padx=(6, 2))
        if f["background"]:
            label(row, "background", p["muted"], f_small, relief="solid", bd=1, padx=3).pack(side="right")
        name = label(row, f["name"], p["text"])
        name.pack(side="left", fill="x", expand=True)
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

    last = {"sig": None}

    def render(force=False):
        p = P()
        v = feed.view(state["host"])
        sig = json.dumps([state["host"], state["dark"], [(r.get("start"), r.get("end"), r.get("running_s") is not None) for r in v["recent"][:3]],
                          len(v["recent"]), len(v["files"]), [r["start"] for r in v["running"]], int(time.time() / 10)])
        for w in (root, header, dot, title, summary, tabs, body, now_head, now_lbl, now_cnt, now_box, rec_head, rec_lbl, rec_cnt, rec_outer,
                  rec_canvas, rec_inner, fil_head, fil_lbl, fil_cnt, fil_outer, fil_canvas, fil_inner, foot, copy):
            w.configure(bg=p["bg"])
        for w in (now_lbl, rec_lbl, fil_lbl, now_cnt, rec_cnt, fil_cnt, summary):
            w.configure(fg=p["muted"])
        title.configure(fg=p["text"])
        copy.configure(fg=p["faint"])
        for b in buttons:
            b.configure(bg=p["card"], fg=p["text"], activebackground=p["line"], highlightbackground=p["line"])
        dark_btn.configure(text="Light" if state["dark"] else "Dark")
        for host, pause_btn in pause_btns.items():
            paused = os.path.exists(pause_files[host])
            pause_btn.configure(text=("Resume " if paused else "Pause ") + host, bg=p["warn"] if paused else p["card"],
                                fg=p["warn_fg"] if paused else p["text"])
            if host in v["hosts"] or paused:
                pause_btn.pack(side="right", padx=(4, 0))
            else:
                pause_btn.pack_forget()
        working = bool(v["running"])
        summary.configure(text="{} · {}".format("{} agent{}".format(len(v["agents"]), "" if len(v["agents"]) == 1 else "s"),
                                                 "Working" if working else "Idle") if v["agents"] else "")

        clear_children(tabs)
        for name in [None] + v["hosts"]:
            on = state["host"] == name
            b = tk.Label(tabs, text=name or "All", font=f_small, padx=8, pady=1, cursor="hand2",
                         bg=p["accent"] if on else p["card"], fg=p["accent_fg"] if on else p["text"])
            b.pack(side="left", padx=(0, 4))
            b.bind("<Button-1>", lambda e, n=name: (state.update(host=n, top=None), state["scroll"].clear(), render(force=True)))

        clear_children(now_box)
        now_cnt.configure(text=str(len(v["running"])) if v["running"] else "")
        if not v["running"]:
            label(now_box, "Nothing running." if v["recent"] else
                  "When Claude, ChatGPT, Cursor or another AI app works in Revit, AutoCAD, SketchUp, Archicad or Tekla through "
                  "T3Lab MCP, each step shows here.", p["muted"], f_small, wraplength=340, justify="left").pack(fill="x")
        for r in v["running"][:6]:
            band = tk.Frame(now_box, bg=p["card"])
            band.pack(fill="x", pady=1)
            tk.Frame(band, bg=ACTIONS.get(r.get("kind"), ACTIONS["read"]), width=4).pack(side="left", fill="y")
            tk.Label(band, text="{} · {} s".format(r["host"], int(r["running_s"])), fg=p["muted"], bg=p["card"],
                     font=f_small).pack(side="right", padx=6)
            tk.Label(band, text="● ", fg=r["color"], bg=p["card"], font=f_small).pack(side="left", padx=(6, 0))
            tk.Label(band, text="{}: {}{}".format(r["agent_name"], r.get("title") or r.get("tool"),
                                                  " · " + r["file"] if r.get("file") else ""),
                     fg=p["text"], bg=p["card"], font=f_base, anchor="w").pack(side="left", fill="x", expand=True)

        if sig == last["sig"] and not force:
            return
        last["sig"] = sig
        top = v["recent"][0]["start"] if v["recent"] else None
        shift = 0
        if state["top"] is not None:
            shift = sum(1 for r in v["recent"] if r["start"] > state["top"])
        state["top"] = top
        clear_children(rec_inner)
        rec_cnt.configure(text="{} steps · scroll for more".format(len(v["recent"])) if len(v["recent"]) > FEED_SHOWN else "")
        if not v["recent"]:
            label(rec_inner, "Nothing yet.", p["muted"]).pack(fill="x")
        for s in v["recent"]:
            step_row(rec_inner, s)
        keep_scroll("recent", rec_canvas, shift * ROW_H)
        clear_children(fil_inner)
        fil_cnt.configure(text="{} files · scroll for more".format(len(v["files"])) if len(v["files"]) > FILES_SHOWN else "")
        if not v["files"]:
            label(fil_inner, "No file yet.", p["muted"]).pack(fill="x")
        for f in v["files"]:
            file_row(fil_inner, f)
        keep_scroll("files", fil_canvas, 0)

    def tick():
        try:
            feed.poll()
            state["polls"] += 1
            if not state["dark_set"] and state["polls"] % 5 == 0:     # MCP Settings or the app changed its theme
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
