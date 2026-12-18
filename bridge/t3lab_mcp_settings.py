"""T3Lab MCP Connection (the add-in's MCP Connection button; called MCP Settings before): connect AI apps to a T3Lab MCP,
check their state, and choose what they may do there.

    python -I t3lab_mcp_settings.py [--host=Revit] [--tab=settings] the window (or: python -I bridge.py settings)
    python -I t3lab_mcp_settings.py --host=Revit --dump          the settings as JSON
    python -I t3lab_mcp_settings.py --host=Revit --set tier=read deny=a,b queue_wait_s=60 audit=off paused=on autostart=off theme=paper

Same file in T3Lab Revit / CAD / SketchUp / Archicad / Tekla MCP (docs/agent-cursors-ui.md): a short version of T3Lab Lite's
MCP Control, for one app: --host, else the app of the folder this file is in (%APPDATA%/T3LabCAD -> AutoCAD, a
checkout -> its bridge). Window title: TITLE. Two tabs:
    Connect    one row per AI app on this PC (Claude = Claude Desktop + Claude Code), its state read from its config file
               (register_mcp.py --check --json): Connected, Update (an old entry), Connect, Failed + Retry. Connect all /
               a row's button runs register_mcp.py for that app, then reads the file again: a row is Connected only when
               the entry there is the one wanted. Remove all, Check again, Details (each app's config files, state and
               what the last run did, and this app's MCP server: running or not, port, calls, queue, the log folder: what the
               add-in's Status button showed), Copy config and Show (the entry for an app not listed).
    Settings   what AI apps may do (tier), blocked tools, the longest wait for a turn, the audit log, pause, start with the app,
               and the look of this window and the Agent Bar (theme)
Saved in %APPDATA%/<data folder>/settings.json (keys this version does not know are kept). Every bridge of that app reads it
before its next call; a --flag or a T3LAB<APP>_* variable in one AI app's config still wins for that app. Pause and
start-with-the-app are the files the app already reads: <data folder>/paused (Archicad, Tekla; the other apps pause from
their Agent Cursors bar) and <data folder>/autostart.off (Revit, AutoCAD). No MCP tool changes these settings: they are the user's.
Theme (T3 Lattice, the colours of T3Lab Harness): auto follows the app's own light / dark theme, which the add-in writes to
<data folder>/host_theme while the app runs (Revit 2024+, AutoCAD; SketchUp on Windows is light); when no app says, Night.
night / paper pick one by hand.
The Python written into the AI apps: <data folder>/python (the one install.ps1 sets up) when there is one, else this one
(python.exe, not pythonw.exe). A Python without tkinter (the embeddable one) opens the window with another Python that has
it (the same search as install.ps1), else settings.json in Notepad.
Standard library only (tkinter for the window), Python 3.8+.
"""

import base64
import glob
import json
import math
import os
import queue
import re
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
import zlib

APPDATA = os.environ.get("APPDATA") or os.path.expanduser("~")
TITLE = "MCP Connection"                                  # the window, and the add-in's button that opens it
# name -> data folder, MCP server name, the experimental tool, files the app reads
HOSTS = {
    "Revit": dict(folder="T3LabRevit", server="t3lab-revit-mcp", code="send_code_to_revit (Python in Revit)", pause=False, autostart=True),
    "AutoCAD": dict(folder="T3LabCAD", server="t3lab-cad-mcp", code="run_command (any AutoCAD command)", pause=False, autostart=True),
    "SketchUp": dict(folder="T3LabSketchUp", server="t3lab-sketchup-mcp", code="eval_ruby (Ruby in SketchUp)", pause=False, autostart=False),
    "Archicad": dict(folder="T3LabArchicad", server="t3lab-archicad-mcp", code="archicad_command (any Archicad command)", pause=True, autostart=False),
    "Tekla": dict(folder="T3LabTekla", server="t3lab-tekla-mcp", code="run_macro (any Tekla macro)", pause=True, autostart=False),
}
ALIASES = {"cad": "AutoCAD", "acad": "AutoCAD", "autocad": "AutoCAD", "su": "SketchUp", "ac": "Archicad", "tekla structures": "Tekla"}
TIERS = ("read", "trusted", "experimental")
TIER_TEXT = {
    "read": "Read only: look at the model, change nothing",
    "trusted": "Change: create, edit, delete, export",
    "experimental": "Everything: also run code with {code}",
}
TIER_CHIPS = (("read", "Read"), ("trusted", "Change"), ("experimental", "Everything"))
DEFAULTS = {"tier": "trusted", "deny": [], "queue_wait_s": 45, "audit": True, "theme": "auto"}
THEMES = ("auto", "night", "paper")
KEYS = "tier, deny, queue_wait_s, audit, paused, autostart, theme"
WAIT_MIN, WAIT_MAX = 5, 600
AI_APPS = "Claude Desktop, Claude Code, Codex, Cursor, VS Code, GitHub Copilot, Gemini CLI, Windsurf and Antigravity"
NO_WINDOW = 0x08000000 if os.name == "nt" else 0          # CREATE_NO_WINDOW
NEW_GROUP = 0x00000200 if os.name == "nt" else 0          # CREATE_NEW_PROCESS_GROUP


# --------------------------------------------------------------------------- smooth corners
# A Tk canvas draws polygons and ovals without anti-aliasing, so on Windows a pill's curve steps (jagged).
# round_rect (in run) draws the straight parts as rectangles and each corner as a small PNG whose edge pixels
# are part-transparent: the coverage of the pixel by the shape, sampled SS x SS times.
SS = 4


def corner_cover(r, ring=False):
    """The top-left corner of a rounded shape of radius r, k x k pixels (k = ceil r): [row][col] -> (outer, inner).

    outer: how much of the pixel the shape covers (0..1); inner: the same for the shape 1 px inside it (the fill
    within a 1 px outline), 0 when there is no ring. The shape runs on past the block to the right and down."""
    k = int(math.ceil(r))
    rows = []
    for j in range(k):
        row = []
        for i in range(k):
            out = inn = 0
            for sj in range(SS):
                dy = max(r - (j + (sj + 0.5) / SS), 0.0)
                for si in range(SS):
                    dx = max(r - (i + (si + 0.5) / SS), 0.0)
                    d2 = dx * dx + dy * dy
                    if d2 <= r * r:
                        out += 1
                        if ring and r > 1 and d2 <= (r - 1) * (r - 1) and i + (si + 0.5) / SS >= 1 and j + (sj + 0.5) / SS >= 1:
                            inn += 1
            row.append((out / float(SS * SS), inn / float(SS * SS)))
        rows.append(row)
    return rows


def png_rgba(w, h, rows):
    """A PNG (bytes) from rows of (r, g, b, a) tuples, 0..255."""
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(bytearray(v for px_ in row for v in px_)) for row in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def corner_png(cover, kx, ky, flip_x, flip_y, fill, outline):
    """One corner (kx x ky pixels, taken from the top-left cover and mirrored) as PNG bytes. fill / outline: (r, g, b)."""
    rows = []
    for j in range(ky):
        row = []
        for i in range(kx):
            a, b = cover[ky - 1 - j if flip_y else j][kx - 1 - i if flip_x else i]
            if a <= 0:
                row.append((0, 0, 0, 0))
                continue
            if outline is None:
                rgb = fill
            else:
                rgb = tuple(int(round((o * (a - b) + f * b) / a)) for o, f in zip(outline, fill))
            row.append(rgb + (int(round(255 * a)),))
        rows.append(row)
    return png_rgba(kx, ky, rows)


def smooth_round(tk, cache, c, x1, y1, x2, y2, r, fill, outline="", tag="shape"):
    """A rounded rectangle on Tk canvas c; x2, y2 are its last pixels. The straight parts are rectangles, each corner an
    anti-aliased image (corner_png), so the curve is smooth. r = half the height: a pill; r = half the side: a circle.

    cache keeps the images (Tk drops one Python no longer holds): one dict per window. outline: a 1 px edge."""
    x1, y1, x2, y2 = (int(round(v)) for v in (x1, y1, x2, y2))
    w, hh = x2 - x1 + 1, y2 - y1 + 1
    if w < 1 or hh < 1:
        return
    r = max(0.0, min(float(r), w / 2.0, hh / 2.0))
    ring = bool(outline) and outline != fill
    if r < 1:
        c.create_rectangle(x1, y1, x2 + 1, y2 + 1, fill=fill, width=0, tags=tag)
        if ring:
            c.create_rectangle(x1, y1, x2, y2, outline=outline, width=1, tags=tag)
        return
    k = int(math.ceil(r))
    kl, kt = min(k, (w + 1) // 2), min(k, (hh + 1) // 2)
    kr, kb = min(k, w - kl), min(k, hh - kt)
    key = (r, kl, kt, kr, kb, fill, outline if ring else "")
    imgs = cache.get(key)
    if imgs is None:
        if len(cache) > 400:                      # a window resized many times: start the cache again
            cache.clear()
        cover = cache.get(("cover", r, ring))
        if cover is None:
            cover = corner_cover(r, ring)
        f = tuple(v // 257 for v in c.winfo_rgb(fill))
        o = tuple(v // 257 for v in c.winfo_rgb(outline)) if ring else None
        try:
            imgs = [tk.PhotoImage(master=c, data=base64.b64encode(corner_png(cover, kx, ky, fx, fy, f, o)).decode("ascii"))
                    for kx, ky, fx, fy in ((kl, kt, False, False), (kr, kt, True, False), (kl, kb, False, True), (kr, kb, True, True))
                    if kx > 0 and ky > 0]
        except tk.TclError:                       # a Tk without PNG (before 8.6): the stepped polygon
            imgs = False
        cache[key] = imgs
        cache[("cover", r, ring)] = cover
    if not imgs:
        n = max(4, int(r))
        pts = []
        for cx, cy, a0 in ((x2 - r, y1 + r, -90), (x2 - r, y2 - r, 0), (x1 + r, y2 - r, 90), (x1 + r, y1 + r, 180)):
            for i in range(n + 1):
                a = math.radians(a0 + 90.0 * i / n)
                pts.extend((cx + r * math.cos(a), cy + r * math.sin(a)))
        c.create_polygon(pts, fill=fill, outline=outline or fill, tags=tag)
        return
    X, Y = x2 + 1, y2 + 1
    for a, b, cc, d in ((x1, y1 + kt, X, Y - kb), (x1 + kl, y1, X - kr, y1 + kt), (x1 + kl, Y - kb, X - kr, Y)):
        if cc > a and d > b:                      # the outline colour first, the fill 1 px inside it
            c.create_rectangle(a, b, cc, d, fill=outline if ring else fill, width=0, tags=tag)
    if ring:
        for a, b, cc, d in ((x1 + 1, y1 + kt, X - 1, Y - kb), (x1 + kl, y1 + 1, X - kr, y1 + kt), (x1 + kl, Y - kb, X - kr, Y - 1)):
            if cc > a and d > b:
                c.create_rectangle(a, b, cc, d, fill=fill, width=0, tags=tag)
    spots = [(x, y) for (x, y), kx, ky in (((x1, y1), kl, kt), ((X - kr, y1), kr, kt), ((x1, Y - kb), kl, kb), ((X - kr, Y - kb), kr, kb))
             if kx > 0 and ky > 0]
    for img, (x, y) in zip(imgs, spots):
        c.create_image(x, y, image=img, anchor="nw", tags=tag)


def host_name(text):
    """'revit', 'CAD', 'T3LabTekla' -> the HOSTS key; ValueError when unknown."""
    low = (text or "").strip().lower()
    for name, h in HOSTS.items():
        if low in (name.lower(), h["folder"].lower()):
            return name
    if low in ALIASES:
        return ALIASES[low]
    raise ValueError("unknown app {!r}: {}".format(text, ", ".join(HOSTS)))


def own_host():
    """The app this copy belongs to: its data folder (installed) or the bridge next to it (a checkout); Revit if neither."""
    here = os.path.dirname(os.path.abspath(__file__))
    for name, h in HOSTS.items():
        if os.path.basename(here).lower() == h["folder"].lower() or \
                os.path.isfile(os.path.join(here, "t3lab_{}_bridge.py".format(h["folder"][5:].lower()))):
            return name
    return "Revit"


def data_dir(host, appdata=None):
    return os.path.join(appdata or APPDATA, HOSTS[host]["folder"])


def settings_file(host, appdata=None):
    return os.path.join(data_dir(host, appdata), "settings.json")


def _flag(host, name, appdata=None):
    return os.path.join(data_dir(host, appdata), name)


def _bool(value):
    if isinstance(value, bool):
        return value
    low = str(value).strip().lower()
    if low in ("1", "true", "yes", "on"):
        return True
    if low in ("0", "false", "no", "off"):
        return False
    raise ValueError("{!r} is not on or off".format(value))


def clean(values):
    """The saved keys, checked: ValueError with a sentence for the user when one is wrong."""
    out = {}
    for key, value in values.items():
        if key == "tier":
            value = str(value).strip().lower()
            if value not in TIERS:
                raise ValueError("tier: read, trusted or experimental")
        elif key == "deny":
            parts = value if isinstance(value, list) else str(value).replace(";", ",").replace("\n", ",").split(",")
            value = sorted({str(p).strip() for p in parts if str(p).strip()})
        elif key == "queue_wait_s":
            try:
                number = float(value)
            except (TypeError, ValueError):
                raise ValueError("queue_wait_s: a number of seconds")
            if not math.isfinite(number) or not WAIT_MIN <= number <= WAIT_MAX:   # inf / nan: no OverflowError
                raise ValueError("queue_wait_s: {} to {} seconds".format(WAIT_MIN, WAIT_MAX))
            value = int(number)
        elif key in ("audit", "paused", "autostart"):
            value = _bool(value)
        elif key == "theme":
            value = str(value).strip().lower()
            if value not in THEMES:
                raise ValueError("theme: auto, night or paper")
        else:
            raise ValueError("unknown setting {!r}: {}".format(key, KEYS))
        out[key] = value
    return out


def _read_saved(host, appdata=None):
    """settings.json as it is (a dict), {} when missing or broken."""
    try:
        with open(settings_file(host, appdata), "r", encoding="utf-8-sig") as f:
            saved = json.load(f)
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError):
        return {}


def load(host, appdata=None):
    """Saved settings over the defaults, plus the pause / start files the app reads."""
    values = dict(DEFAULTS)
    saved = _read_saved(host, appdata)
    for key in DEFAULTS:
        if key in saved:
            try:
                values.update(clean({key: saved[key]}))
            except ValueError:
                pass   # a hand-edited bad value: the default
    h = HOSTS[host]
    if h["pause"]:
        values["paused"] = os.path.exists(_flag(host, "paused", appdata))
    if h["autostart"]:
        values["autostart"] = not os.path.exists(_flag(host, "autostart.off", appdata))
    return values


def save(host, changes, appdata=None):
    """Write the changed settings (keys this version does not know stay in the file); returns the settings as load() reads them."""
    changes = clean(changes)
    h = HOSTS[host]
    if "paused" in changes and not h["pause"]:
        raise ValueError("{} pauses from its Agent Cursors bar, not from a file".format(host))
    if "autostart" in changes and not h["autostart"]:
        raise ValueError("{} has no start-with-the-app setting".format(host))
    folder = data_dir(host, appdata)
    os.makedirs(folder, exist_ok=True)
    saved = {k: v for k, v in changes.items() if k in DEFAULTS}
    if saved:
        current = _read_saved(host, appdata)
        current.update({k: v for k, v in load(host, appdata).items() if k in DEFAULTS})
        current.update(saved)
        path = settings_file(host, appdata)
        tmp = "{}.{}.tmp".format(path, os.getpid())
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(current, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    if "paused" in changes:
        _set_file(_flag(host, "paused", appdata), changes["paused"], "")
    if "autostart" in changes:
        _set_file(_flag(host, "autostart.off", appdata), not changes["autostart"],
                  "T3Lab {} MCP does not start with {} while this file exists.".format(host, host))
    return load(host, appdata)


def saved_at(host, appdata=None):
    """When settings.json was last written (epoch seconds), None when it never was."""
    try:
        return os.path.getmtime(settings_file(host, appdata))
    except OSError:
        return None


def _set_file(path, present, text):
    if present and not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    elif not present and os.path.exists(path):
        os.remove(path)


def host_theme(host, appdata=None):
    """'dark' or 'light' as the app's add-in wrote it to <data folder>/host_theme while the app runs; None when it did not."""
    try:
        with open(_flag(host, "host_theme", appdata), "r", encoding="utf-8") as f:
            word = f.read().strip().lower()
    except OSError:
        return None
    return word if word in ("dark", "light") else None


def resolve_theme(choice, host_word):
    """The T3 Lattice theme to draw: night or paper. auto follows the app (dark -> night, light -> paper), else night."""
    if choice in ("night", "paper"):
        return choice
    return "paper" if host_word == "light" else "night"


def bridge_path(host, appdata=None):
    """The installed bridge (data folder), else one next to this file (a checkout)."""
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (os.path.join(data_dir(host, appdata), "bridge.py"), os.path.join(here, "bridge.py"),
              os.path.join(here, "t3lab_{}_bridge.py".format(HOSTS[host]["folder"][5:].lower()))):
        if os.path.isfile(p):
            return p
    return None


def register_script(host, appdata=None):
    """register_mcp.py: in the data folder (installed) or next to this file, else scripts/ of a checkout."""
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (os.path.join(data_dir(host, appdata), "register_mcp.py"), os.path.join(here, "register_mcp.py"),
              os.path.join(here, "..", "scripts", "register_mcp.py")):
        if os.path.isfile(p):
            return os.path.abspath(p)
    return None


# --------------------------------------------------------------------------- Python (one search, as install.ps1 and the add-ins)

def _console(exe):
    """python.exe, not pythonw.exe: the AI apps read the bridge's stdout."""
    if exe and exe.lower().endswith("pythonw.exe"):
        return exe[:-11] + "python.exe"
    return exe


def _windowed(exe):
    """pythonw.exe next to python.exe on Windows (no console window behind a window), else the same Python."""
    if os.name == "nt" and exe and exe.lower().endswith("python.exe"):
        w = exe[:-10] + "pythonw.exe"
        if os.path.isfile(w):
            return w
    return exe


def _version_key(path):
    m = re.search(r"Python(\d)(\d+)", path, re.I)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def find_pythons(host=None, appdata=None):
    """Every Python 3 on this PC, in install.ps1's order: <data folder>/python (embedded), the py launcher, python / python3
    on PATH (not the WindowsApps stub), %LOCALAPPDATA%/Programs/Python, Program Files, C:/Python3*; this one last."""
    out = []

    def add(p):
        if p and os.path.isfile(p) and os.path.normcase(os.path.abspath(p)) not in [os.path.normcase(os.path.abspath(x)) for x in out]:
            out.append(p)
    if os.name == "nt":
        if host:
            add(os.path.join(data_dir(host, appdata), "python", "python.exe"))
        launcher = shutil.which("py")
        if launcher:
            try:
                r = subprocess.run([launcher, "-3", "-c", "import sys; print(sys.executable)"], stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, timeout=15, creationflags=NO_WINDOW)
                add(r.stdout.decode("utf-8", "replace").strip())
            except (OSError, subprocess.SubprocessError):
                pass
        for name in ("python", "python3"):
            p = shutil.which(name)
            if p and "windowsapps" not in p.lower():
                add(p)
        roots = [os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Python"),
                 os.environ.get("ProgramFiles", r"C:\Program Files"), "C:\\"]
        for root in roots:
            for d in sorted(glob.glob(os.path.join(root, "Python3*")), key=_version_key, reverse=True):
                add(os.path.join(d, "python.exe"))
    else:
        for name in ("python3", "python"):
            add(shutil.which(name))
        for d in sorted(glob.glob("/usr/bin/python3.*") + glob.glob("/usr/local/bin/python3.*") + glob.glob("/opt/homebrew/bin/python3.*")):
            if re.search(r"python3\.\d+$", d):
                add(d)
    add(_console(sys.executable))
    return out


def python_path(host=None, appdata=None):
    """The Python written into the AI apps: <data folder>/python when install.ps1 set it up, else this one."""
    if os.name == "nt" and host:
        embedded = os.path.join(data_dir(host, appdata), "python", "python.exe")
        if os.path.isfile(embedded):
            return embedded
    return _console(sys.executable or "python")


def python_with_tk(host=None, appdata=None):
    """Another Python on this PC that has tkinter (for a window when this one has none), else None."""
    me = os.path.normcase(os.path.abspath(_console(sys.executable or "")))
    for p in find_pythons(host, appdata):
        if os.path.normcase(os.path.abspath(p)) == me:
            continue
        try:
            r = subprocess.run([p, "-I", "-c", "import tkinter"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=20, creationflags=NO_WINDOW)
            if r.returncode == 0:
                return p
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def config_snippet(host, appdata=None):
    """The mcpServers entry for an AI app Connect does not know (most use this JSON)."""
    bridge = bridge_path(host, appdata) or os.path.join(data_dir(host, appdata), "bridge.py")
    return json.dumps({"mcpServers": {HOSTS[host]["server"]: {"command": python_path(host, appdata), "args": ["-I", bridge]}}}, indent=2)


def connect_command(host, mode, appdata=None, clients=None):
    """register_mcp.py [--check --json | --remove] [--clients a,b] with this app's bridge and Python; None without them."""
    bridge, script = bridge_path(host, appdata), register_script(host, appdata)
    if script is None:
        return None
    cmd = [_console(sys.executable), "-I", script]
    if bridge:
        cmd += ["--bridge", bridge, "--python", python_path(host, appdata)]
    elif mode != "check":
        return None
    if mode == "check":
        cmd += ["--check", "--json"]
    elif mode == "remove":
        cmd.append("--remove")
    if clients:
        cmd += ["--clients", ",".join(clients)]
    return cmd


# --------------------------------------------------------------------------- Connect, without the window

# row key, name, the register_mcp.py clients it writes, logo; Claude Desktop and Claude Code are one row
UI_ROWS = (
    ("claude", "Claude", ("claude-desktop", "claude-code"), "claude"),
    ("codex", "Codex", ("codex",), "codex"),
    ("cursor", "Cursor", ("cursor",), "cursor"),
    ("vscode", "VS Code", ("vscode",), "vscode"),
    ("copilot", "GitHub Copilot", ("copilot",), "copilot"),
    ("gemini", "Gemini CLI", ("gemini",), "gemini"),
    ("antigravity", "Antigravity", ("antigravity",), None),
    ("windsurf", "Windsurf", ("windsurf",), "windsurf"),
)
ROW = {r[0]: r for r in UI_ROWS}
PART = {"claude-desktop": "Desktop", "claude-code": "Code"}
QUIT = "quit Claude Desktop, then Retry"


def run_tree(cmd, timeout=120):
    """(exit code, stdout): a subprocess with no console window; a timeout ends its children too (the claude CLI)."""
    kw = dict(stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    if os.name == "nt":
        kw["creationflags"] = NO_WINDOW | NEW_GROUP
    else:
        kw["start_new_session"] = True
    p = subprocess.Popen(cmd, **kw)
    try:
        out, _ = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=NO_WINDOW, timeout=30)
            else:
                os.killpg(p.pid, signal.SIGKILL)
        except (OSError, subprocess.SubprocessError):
            pass
        p.kill()
        p.communicate()
        raise
    return p.returncode, out.decode("utf-8", "replace")


def run_register(host, mode, clients=None, appdata=None, timeout=120):
    """register_mcp.py's results by client ({} and a reason when it could not run)."""
    cmd = connect_command(host, mode, appdata, clients)
    if cmd is None:
        return {}, "register_mcp.py or the bridge is missing: run install.ps1 again (README)"
    try:
        code, out = run_tree(cmd, timeout)
    except subprocess.TimeoutExpired:
        return {}, "no answer in {} s".format(timeout)
    except OSError as ex:
        return {}, "could not run Python: {}".format(ex)
    lines = [l for l in out.strip().splitlines() if l.startswith("{")]
    try:
        results = json.loads(lines[-1])["results"]
    except (IndexError, ValueError, KeyError, TypeError):
        return {}, (out.strip().splitlines() or ["no output"])[-1][:200]
    return {r.get("client"): r for r in results}, ""


def check_clients(host, clients=None, appdata=None):
    """register_mcp.py --check --json: {client: record}, and a reason when it could not run."""
    return run_register(host, "check", clients, appdata)


def read_server(host, appdata=None, timeout=20):
    """bridge.py status (the JSON line it prints), or None: the add-in's old Status button, for Details."""
    bridge = bridge_path(host, appdata)
    if bridge is None:
        return None
    try:
        _, out = run_tree([_console(sys.executable), "-I", bridge, "status"], timeout)
    except (subprocess.TimeoutExpired, OSError):
        return None
    for raw in reversed(out.strip().splitlines()):
        if raw.startswith("{"):
            try:
                data = json.loads(raw)
                return data if isinstance(data, dict) else None
            except ValueError:
                return None
    return None


def logs_dir(host, appdata=None):
    return os.path.join(data_dir(host, appdata), "logs")


def server_text(host, status, appdata=None):
    """Details, first lines: the MCP server of this app (what its Status button showed: each running instance, its port,
    calls and queue; the bridge's options) and the log folder. status: read_server's answer (None: not read)."""
    lines = []
    if not isinstance(status, dict):
        lines.append("..   Server              not read (Check again)")
    else:
        instances = [i for i in status.get("instances") or [] if isinstance(i, dict)]
        if not instances:
            lines.append("..   Server              {} is not running, or its MCP server is off".format(host))
        for i in instances:
            bits = ["port {}".format(i["port"])] if i.get("port") else []
            for key in ("revit", "acad", "autocad", "sketchup", "archicad", "tekla", "active_document", "document"):
                if i.get(key) and isinstance(i[key], (str, int)):
                    bits.append(str(i[key]))
            if isinstance(i.get("calls"), int):
                bits.append("{} calls".format(i["calls"]))
            q = i.get("queue")
            if isinstance(q, dict):
                bits.append("busy" if q.get("busy") else "idle" + (", {} waiting".format(q["waiting"]) if q.get("waiting") else ""))
            if i.get("authorized") is False:
                bits.append("not authorized (old token: restart {})".format(host))
            lines.append("ok   Server              running - " + ", ".join(bits))
        opts = ["bridge {}".format(status["bridge"])] if status.get("bridge") else []
        if status.get("tier"):
            opts.append("tier " + str(status["tier"]))
        if status.get("queue_wait_s") is not None:
            opts.append("wait {} s".format(status["queue_wait_s"]))
        if status.get("paused"):
            opts.append("paused")
        if opts:
            lines.append("       " + ", ".join(opts))
    lines.append("       logs: " + logs_dir(host, appdata))
    return "\n".join(lines)


def _say(reason):
    """'Written, but ...' -> 'written, but ...' after 'Failed: '; a file name stays as it is."""
    reason = (reason or "failed").strip().rstrip(".")
    first = reason.split(" ", 1)[0]
    if first[:1].isupper() and "." not in first and not first.isupper():
        reason = reason[0].lower() + reason[1:]
    return reason


def row_view(row, recs, action=None, before=None):
    """What a Connect row shows. row: a UI_ROWS key; recs: check records by client (read after the action, if any);
    action: register_mcp.py's results of the run just done; before: the row's state before it.
    -> {state: connected|update|connect|failed|missing, sub, tone: ok|warn|err|None, button: Connect|Update|Retry|None}"""
    key, name, clients, _ = ROW[row]
    acted = action or {}
    present = [c for c in clients if c in recs and (recs[c].get("found") or recs[c].get("status") != "not_found"
                                                     or (c in acted and acted[c].get("status") not in ("not_found", None)))]
    if not present:
        return dict(state="missing", sub="", tone=None, button=None)
    status = {c: recs[c].get("status") for c in present}
    multi = len(present) > 1

    def label(c):
        return PART.get(c, name)

    def reason_of(c):
        a = acted.get(c) or {}
        if a.get("state") == "needs_quit" or status[c] == "needs_quit":
            return QUIT
        if a.get("state") == "error" or a.get("status") == "fail":
            return _say(a.get("reason") or a.get("detail"))
        return _say(recs[c].get("reason") or "the file reads back different")

    if action is not None:
        bad = [c for c in present if status[c] != "connected"]
        if not bad:
            wrote = [c for c in present if (acted.get(c) or {}).get("status") == "registered"]
            if multi:
                sub = "{} files written and checked".format(len(present)) if wrote else "Already set, checked"
            elif wrote:
                sub = "Updated and checked" if before == "update" else "Written and checked"
            else:
                sub = "Already set, checked"
            return dict(state="connected", sub=sub, tone="ok", button=None)
        if multi:
            good = [c for c in present if c not in bad]
            parts = (["{} file OK.".format(" and ".join(label(c) for c in good))] if good else []) + \
                    ["{} file not written: {}".format(label(c), reason_of(c)) for c in bad]
            sub = " ".join(parts)
        else:
            sub = "Failed: " + reason_of(bad[0])
        return dict(state="failed", sub=sub, tone="err", button="Retry")
    if all(status[c] == "connected" for c in present):
        return dict(state="connected", sub="", tone=None, button=None)
    errors = [c for c in present if status[c] == "error"]
    if errors:
        sub = "; ".join(("{}: ".format(label(c)) if multi else "") + _say(recs[c].get("reason")) for c in errors)
        return dict(state="failed", sub="Failed: " + sub, tone="err", button="Retry")
    stale = [c for c in present if status[c] == "stale"]
    quit_first = [c for c in present if status[c] == "needs_quit"]
    parts = []
    for c in present:
        if status[c] == "connected" and multi:
            parts.append("{} is set".format(label(c)))
        elif status[c] == "stale":
            r = _say(recs[c].get("reason") or "an old entry")
            parts.append("{} {}".format(label(c), r) if multi else r[0].upper() + r[1:])
        elif status[c] == "needs_quit":
            parts.append("Quit Claude Desktop first" if parts else "Quit Claude Desktop first, then Connect")
        elif multi:
            parts.append("{} is not".format(label(c)))
    some_set = multi and any(status[c] == "connected" for c in present)
    sub = "; ".join(parts) if (stale or quit_first or some_set) else ""
    return dict(state="update" if stale else "connect", sub=sub, tone="warn" if sub else None,
                button="Update" if stale else "Connect")


def summary(views, ran=False):
    """The footer line: what the rows say together."""
    shown = [v for v in views.values() if v["state"] != "missing"]
    if not shown:
        return "No AI app found on this PC: use Copy config"
    ok = sum(1 for v in shown if v["state"] == "connected")
    failed = sum(1 for v in shown if v["state"] == "failed")
    need = len(shown) - ok - failed
    if ran:
        text = "{} connected and checked".format(ok) + (", {} failed".format(failed) if failed else "") + \
               (", {} not run".format(need) if need else "")
        return text + ". Restart the apps to load it."
    if not failed and not need:
        return "All {} apps connected".format(ok) if ok > 1 else "Connected"
    words = []
    if need:
        words.append("{} app{} need{} Connect or Update".format(need, "s" if need > 1 else "", "" if need > 1 else "s"))
    if failed:
        words.append("{} failed".format(failed))
    return ", ".join(words)


DETAIL_MARK = {"connected": "OK  ", "stale": "OLD ", "needs_quit": "QUIT", "error": "FAIL", "not_connected": "--  "}


def details_text(recs, written=None):
    """Details: each AI app found, its state and config file(s), and what the last run wrote there (register_mcp.py's
    words, as the results console of the old window showed them). recs: check records by client; written: last results."""
    written = written or {}
    lines = []
    for _, _, clients, _ in UI_ROWS:
        for c in clients:
            rec = recs.get(c) or {}
            if not rec or (rec.get("status") == "not_found" and c not in written):
                continue
            status = rec.get("status") or "unknown"
            reason = rec.get("reason") or ""
            lines.append("{} {:<20} {}{}".format(DETAIL_MARK.get(status, "..  "), rec.get("label") or c, status.replace("_", " "),
                                                 " - " + reason if reason else ""))
            paths = [f.get("path") for f in rec.get("files") or [] if f.get("path")] or [rec.get("path")] * bool(rec.get("path"))
            lines += ["       " + p for p in paths]
            w = written.get(c)
            if w:
                lines.append("       last run: {}{}".format((w.get("status") or "").replace("_", " "),
                                                         " - " + w["detail"] if w.get("detail") else ""))
    return "\n".join(lines) or "No AI app found on this PC"


def connect_row(host, row, mode="register", appdata=None, before=None):
    """Connect (or remove) one row's apps, then read their files again: (view, check records, write results, reason)."""
    clients = list(ROW[row][2])
    written, why = run_register(host, mode, clients, appdata)
    recs, why2 = check_clients(host, clients, appdata)
    if not recs:
        return dict(state="failed", sub="Failed: " + (why or why2), tone="err", button="Retry"), {}, written, why or why2
    if not written and why:
        written = {c: {"client": c, "status": "fail", "state": "error", "detail": why, "reason": why} for c in clients}
    if mode == "remove":                       # removed only when the files read back without the entry
        view = row_view(row, recs)
        still = [c for c in clients if (recs.get(c) or {}).get("status") in ("connected", "stale", "needs_quit")]
        if still:
            a = written.get(still[0]) or {}
            reason = QUIT if a.get("state") == "needs_quit" else _say(a.get("reason") or a.get("detail") or "the file still has it")
            view.update(sub="Not removed: " + reason, tone="err")
        elif view["state"] != "missing":
            view.update(sub="Removed and checked", tone="ok")
        return view, recs, written, why
    return row_view(row, recs, written, before), recs, written, why


# --------------------------------------------------------------------------- the window

# T3 Lattice (T3Lab Harness design/design-system/tokens.css): Night and Paper. Surfaces s1-s4 step up from the canvas; cards
# are solid, no borders; one primary pill per view (ink on paper / paper on night); cyan is the focus and the switch;
# green / yellow / red only for data (a row's state). Orange is not used here (it marks external AI apps on the Agent Bar).
NIGHT = dict(canvas="#0A0A0A", s1="#141416", s2="#1B1B1E", s3="#242428", s4="#2E2E33", line="#222226", text="#ECECEF",
             t2="#A1A1AA", t3="#8B8B95", pbg="#F4F4F5", pfg="#0A0A0A", phover="#D4D4D8", focus="#3FD0E8", ok="#5ACB6A",
             warn="#EFD443", err="#F0503F", select="#34343A")
PAPER = dict(canvas="#FAFAFA", s1="#FFFFFF", s2="#F5F5F5", s3="#EDEDED", s4="#E3E3E3", line="#EBEBEB", text="#0A0A0A",
             t2="#52525B", t3="#5F5F69", pbg="#0A0A0A", pfg="#FFFFFF", phover="#2E2E33", focus="#0B8FAA", ok="#2E9A41",
             warn="#B08F00", err="#D93A2B", select="#D6D6D6")
PALETTES = {"paper": PAPER, "night": NIGHT}


def tier_line(host, tier):
    """The words under 'What AI apps may do' for a tier."""
    if tier == "experimental":
        name, _, what = HOSTS[host]["code"].partition(" (")
        return "Also run {} ({})".format(what.rstrip(")"), name)
    sub = TIER_TEXT[tier].split(": ", 1)[1]
    return sub[0].upper() + sub[1:]


def short_path(path, keep=40):
    """%APPDATA%\\T3LabRevit\\bridge.py; a long path cut in the middle."""
    if not path:
        return ""
    if os.name == "nt" and path.lower().startswith(APPDATA.lower()):
        path = "%APPDATA%" + path[len(APPDATA):]
    if len(path) > keep:
        path = path[:keep // 2 - 1] + "\u2026" + path[-(keep // 2):]
    return path


def run(host, tab="connect", pending=None):
    """The window. pending: the Settings edits not saved yet, carried over when a theme pick opens the window again."""
    import tkinter as tk
    from tkinter import font as tkfont

    if os.name == "nt":
        try:   # sharp text on a scaled screen
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (ImportError, AttributeError, OSError):
            pass
    choice = load(host)["theme"]
    theme = resolve_theme(choice, host_theme(host))
    P = PALETTES[theme]
    h = HOSTS[host]
    root = tk.Tk()
    root.title("{} {}".format(host, TITLE))   # "AutoCAD MCP Connection": the caption names the window once
    root.configure(bg=P["s1"])
    if os.name == "nt":
        try:   # Windows 11: rounded window corners and a title bar in the window's theme (Windows 10 ignores both)
            import ctypes
            root.update_idletasks()
            hwnd = int(root.wm_frame(), 16)
            for attr, value in ((33, 2), (20, 1 if theme == "night" else 0)):   # DWMWA_WINDOW_CORNER_PREFERENCE=ROUND, DARK_MODE
                v = ctypes.c_int(value)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
        except (ImportError, AttributeError, OSError, ValueError, tk.TclError):
            pass
    families = set(tkfont.families(root))
    ui = next((f for f in ("Inter", "Segoe UI Variable Text", "Segoe UI", "Helvetica Neue", "DejaVu Sans") if f in families), "TkDefaultFont")
    mono = next((f for f in ("Cascadia Mono", "Consolas", "JetBrains Mono", "Menlo", "DejaVu Sans Mono") if f in families), "TkFixedFont")
    F = dict(title=(ui, 11, "bold"), head=(ui, 10, "bold"), body=(ui, 10), small=(ui, 9), mono=(mono, 8), btn=(ui, 9, "bold"),
             btn2=(ui, 9))
    px = root.winfo_fpixels("1i") / 96.0          # 1.0 at 100 %, 1.25 at 125 %

    def S(v):
        return int(round(v * px))
    state = {"busy": False, "tab": None, "views": {}, "recs": {}, "written": {}, "confirm": None}
    jobs = queue.Queue()
    images = []                                   # Tk drops an image Python no longer holds

    def poll():
        try:
            while True:
                jobs.get_nowait()()
        except queue.Empty:
            pass
        state["poll"] = root.after(40, poll)
    state["poll"] = root.after(40, poll)

    def reopen():
        """Close for a new look: the window opens again (run's caller) once this one is gone; no poll left behind."""
        state["reopen"] = True
        root.after_cancel(state["poll"])
        root.destroy()

    def in_ui(fn):
        jobs.put(fn)

    def background(work):
        threading.Thread(target=work, daemon=True).start()

    # -- shapes: Tk frames are square, a canvas draws the rounded shape and a frame inside holds the widgets
    corners = {}                                  # the anti-aliased corner images, kept while the window is open

    def round_rect(c, x1, y1, x2, y2, r, fill, tag="shape", outline=""):
        smooth_round(tk, corners, c, x1, y1, x2, y2, r, fill, outline, tag)

    class Box(tk.Canvas):
        """A rounded, solid surface. expand: it fills what it is given; else it is as tall as what is inside.

        The frame that holds the widgets is square, so it sits inset (by inset) from the edge: were it flush,
        it would paint over the rounded corners. Callers take inset off their own padding."""

        def __init__(self, parent, fill, r, pad=0, expand=False, outline=""):
            tk.Canvas.__init__(self, parent, bg=parent["bg"], highlightthickness=0, bd=0, width=1, height=1)
            self.inset = int(math.ceil(r * 0.3)) + 1 if r >= 2 else 0   # 0.3 r: past the corner arc on the diagonal
            pad = max(pad, self.inset)
            self.configure(width=2 * pad + 2, height=2 * pad + 2)   # Tk maps (and so sizes) only a window it can show
            self.fill, self.r, self.pad, self.expand, self.outline = fill, r, pad, expand, outline
            self.inner = tk.Frame(self, bg=fill)
            self.win = self.create_window(pad, pad, window=self.inner, anchor="nw")
            self.bind("<Configure>", self.draw)
            self.inner.bind("<Configure>", self.fit)

        def draw(self, e=None):
            w, hh = self.winfo_width(), self.winfo_height()
            self.delete("shape")
            round_rect(self, 0, 0, w - 1, hh - 1, self.r, self.fill, outline=self.outline)
            self.tag_lower("shape")
            self.itemconfigure(self.win, width=max(1, w - 2 * self.pad))
            if self.expand:
                self.itemconfigure(self.win, height=max(1, hh - 2 * self.pad))

        def fit(self, e=None):
            if not self.expand:
                self.configure(height=self.inner.winfo_reqheight() + 2 * self.pad)

        def recolour(self, outline):
            self.outline = outline
            self.draw()

    def label(parent, text="", font=None, fg=None, wrap=False, **kw):
        lab = tk.Label(parent, text=text, font=font or F["body"], fg=fg or P["text"], bg=parent["bg"], anchor="w", justify="left",
                       bd=0, padx=0, pady=0, **kw)
        if wrap:   # wrap at the width it is given (a long hint never runs under the control beside it)
            lab.bind("<Configure>", lambda e: lab.configure(wraplength=max(40, e.width)))
        return lab

    class Pill(tk.Canvas):
        """A pill button: primary (one per view), secondary, small, ghost, danger (text only)."""

        def __init__(self, parent, text, command, kind="secondary", min_w=0):
            tk.Canvas.__init__(self, parent, bg=parent["bg"], highlightthickness=0, bd=0, cursor="hand2")
            self.text, self.command, self.kind, self.min_w = text, command, kind, min_w
            self.on, self.hover, self.colour = True, False, None
            self.font = F["btn"] if kind == "primary" else F["btn2"]
            self.bind("<Enter>", lambda e: self.set_hover(True))
            self.bind("<Leave>", lambda e: self.set_hover(False))
            self.bind("<ButtonRelease-1>", lambda e: self.on and self.command and self.command())
            self.draw()

        def draw(self):
            f = tkfont.Font(root, font=self.font)
            hh = S({"primary": 32, "small": 24}.get(self.kind, 28))
            pad = S({"primary": 18, "small": 10, "ghost": 8, "danger": 8}.get(self.kind, 14))
            w = max(f.measure(self.text) + 2 * pad, S(self.min_w))
            self.configure(width=w, height=hh)
            self.delete("all")
            fill = {"primary": P["phover"] if self.hover else P["pbg"], "secondary": P["s4"] if self.hover else P["s3"],
                    "small": P["s4"] if self.hover else P["s3"]}.get(self.kind)
            if fill and (self.on or self.kind != "primary"):
                round_rect(self, 0, 0, w - 1, hh - 1, hh / 2.0, fill)
            elif self.kind == "primary":
                round_rect(self, 0, 0, w - 1, hh - 1, hh / 2.0, P["s4"])
            fg = self.colour or {"primary": P["pfg"], "ghost": P["text"] if self.hover else P["t2"], "danger": P["err"]}.get(self.kind, P["text"])
            if not self.on:
                fg = P["t3"]
            self.create_text(w // 2, hh // 2, text=self.text, font=self.font, fill=fg)

        def set_hover(self, on):
            self.hover = on and self.on
            self.draw()

        def set(self, text=None, on=None, colour=None):
            if text is not None:
                self.text = text
            if on is not None:
                self.on = on
                self.configure(cursor="hand2" if on else "arrow")
            self.colour = colour
            self.draw()

    class Segmented(tk.Canvas):
        """Chips in one pill track: the chosen one is a lighter pill (Read | Change | Everything, Auto | Night | Paper)."""

        def __init__(self, parent, options, var):
            tk.Canvas.__init__(self, parent, bg=parent["bg"], highlightthickness=0, bd=0, cursor="hand2")
            self.options, self.var, self.spans = options, var, []
            self.font = F["btn2"]
            self.bind("<Button-1>", self.click)
            var.trace_add("write", lambda *_: self.draw())
            self.draw()

        def draw(self):
            f = tkfont.Font(root, font=self.font)
            bold = tkfont.Font(root, font=(ui, 9, "bold"))
            hh, pad, inset = S(30), S(12), S(2)
            widths = [max(f.measure(t), bold.measure(t)) + 2 * pad for _, t in self.options]
            w = sum(widths) + 2 * inset
            self.configure(width=w, height=hh)
            self.delete("all")
            round_rect(self, 0, 0, w - 1, hh - 1, hh / 2.0, P["s3"])
            x, self.spans = inset, []
            for (key, text), cw in zip(self.options, widths):
                on = self.var.get() == key
                if on:
                    round_rect(self, x, inset, x + cw - 1, hh - inset - 1, (hh - 2 * inset) / 2.0, P["s1"])
                self.create_text(x + cw // 2, hh // 2, text=text, font=(ui, 9, "bold") if on else self.font,
                                 fill=P["text"] if on else P["t2"])
                self.spans.append((x, x + cw, key))
                x += cw

        def click(self, e):
            for a, b, key in self.spans:
                if a <= e.x < b:
                    self.var.set(key)

    class Switch(tk.Canvas):
        def __init__(self, parent, var):
            tk.Canvas.__init__(self, parent, width=S(30), height=S(18), bg=parent["bg"], highlightthickness=0, cursor="hand2")
            self.var = var
            self.bind("<Button-1>", lambda e: var.set(not var.get()))
            var.trace_add("write", lambda *_: self.draw())
            self.draw()

        def draw(self):
            self.delete("all")
            w, hh, on = S(30), S(18), self.var.get()
            round_rect(self, 0, 0, w - 1, hh - 1, hh / 2.0, P["focus"] if on else P["s4"])
            k = hh - S(4)
            x = w - S(2) - k if on else S(2)
            round_rect(self, x, S(2), x + k - 1, S(2) + k - 1, k / 2.0, P["s1"])

    class Spinner(tk.Canvas):
        def __init__(self, parent):
            tk.Canvas.__init__(self, parent, width=S(12), height=S(12), bg=parent["bg"], highlightthickness=0)
            self.angle, self.alive = 90, True
            self.bind("<Destroy>", lambda e: setattr(self, "alive", False))
            self.turn()

        def turn(self):
            if not self.alive:
                return
            self.delete("all")
            d = S(12) - 2
            self.create_oval(1, 1, d, d, outline=P["s4"], width=2)
            self.create_arc(1, 1, d, d, start=self.angle, extent=100, style="arc", outline=P["focus"], width=2)
            self.angle = (self.angle - 30) % 360
            self.after(70, self.turn)

    def photo(data):
        try:
            img = tk.PhotoImage(data="".join(data))
        except tk.TclError:          # a Tk without PNG (before 8.6)
            return None
        images.append(img)
        return img

    def nearest(sizes, want):
        return min(sizes, key=lambda s: abs(s - want))

    def logo_tile(parent, key, name):
        size = S(28)
        c = tk.Canvas(parent, width=size, height=size, bg=parent["bg"], highlightthickness=0)
        round_rect(c, 0, 0, size - 1, size - 1, S(7), P["s3"])
        img = None
        if key:
            px_ = nearest((18, 23, 27), 18 * px)
            data = VENDOR_LOGOS.get((key, "any", px_)) or VENDOR_LOGOS.get((key, theme, px_))
            img = photo(data) if data else None
        if img is not None:
            c.create_image(size // 2, size // 2, image=img)
        else:                         # no logo (Antigravity): its letter
            c.create_text(size // 2, size // 2, text=name[:1], font=F["head"], fill=P["t2"])
        return c

    def dot(parent, colour):
        c = tk.Canvas(parent, width=S(6), height=S(6), bg=parent["bg"], highlightthickness=0)
        round_rect(c, 0, 0, S(6) - 1, S(6) - 1, S(6) / 2.0, colour)
        return c

    def line(parent):
        return tk.Frame(parent, bg=P["line"], height=1)

    # ------------------------------------------------------------------ the window: header, tabs, page, footer
    try:
        sizes = ((theme, 16), (theme, 24), ("tile", 32), ("tile", 48))
        root.iconphoto(True, *[tk.PhotoImage(data="".join(ICON[k])) for k in sizes])
    except tk.TclError:
        pass
    # one layer: the content sits straight on the window (the window is the frame; a rounded panel inside it read as a
    # box in a box), and only the cards below are surfaces of their own
    inner = tk.Frame(root, bg=P["s1"])
    inner.pack(fill="both", expand=True, padx=S(20))

    bridge = bridge_path(host)
    script = register_script(host)
    head = tk.Frame(inner, bg=P["s1"])
    head.pack(fill="x", pady=(S(16), S(8)))
    mark = photo(WORDMARK.get((theme, nearest((13, 16, 20), 13 * px))) or ())
    if mark is not None:
        tk.Label(head, image=mark, bg=P["s1"], bd=0).pack(side="left")
    else:
        label(head, "T3Lab", F["title"]).pack(side="left")
    ready = bridge is not None and script is not None
    chip = Box(head, P["s2"], S(12), pad=0)
    chip_row = tk.Frame(chip.inner, bg=P["s2"])
    chip_row.pack(padx=S(10) - chip.inset, pady=max(0, S(4) - chip.inset))
    dot(chip_row, P["ok"] if ready else P["err"]).pack(side="left", padx=(0, S(6)))
    label(chip_row, "Bridge ready" if ready else "Bridge not installed", F["small"], P["t2"]).pack(side="left")
    chip_row.update_idletasks()
    chip.configure(width=chip_row.winfo_reqwidth() + S(20))
    chip.pack(side="right")

    tabbar = tk.Frame(inner, bg=P["s1"])
    tabbar.pack(fill="x", pady=(0, S(12)))
    footer = tk.Frame(inner, bg=P["s1"])
    footer.pack(side="bottom", fill="x", pady=(S(8), S(16)))
    body = tk.Frame(inner, bg=P["s1"])
    body.pack(fill="both", expand=True)
    pages = {"connect": tk.Frame(body, bg=P["s1"]), "settings": tk.Frame(body, bg=P["s1"])}
    feet = {"connect": tk.Frame(footer, bg=P["s1"]), "settings": tk.Frame(footer, bg=P["s1"])}

    def card(parent, pady=(0, S(6))):
        b = Box(parent, P["s2"], S(10))
        b.pack(fill="x", pady=pady)
        content = tk.Frame(b.inner, bg=P["s2"])
        content.pack(fill="x", padx=S(12) - b.inset, pady=(S(12) - b.inset, S(10) - b.inset))
        return content

    def card_head(parent, title, sub):
        top = tk.Frame(parent, bg=parent["bg"])
        top.pack(fill="x")
        right = tk.Frame(top, bg=parent["bg"])
        right.pack(side="right", padx=(S(12), 0))
        words = tk.Frame(top, bg=parent["bg"])
        words.pack(side="left", fill="x", expand=True)
        label(words, title, F["head"]).pack(fill="x")
        meta = label(words, sub, F["small"], P["t3"], wrap=True)
        meta.pack(fill="x")
        return right, meta

    # ------------------------------------------------------------------ Connect
    page = pages["connect"]
    apps = card(page)
    apps_right, _ = card_head(apps, "AI apps", "Adds {} to each app. Its config is backed up first.".format(h["server"]))
    rows_box = tk.Frame(apps, bg=P["s2"])
    rows_box.pack(fill="x", pady=(S(6), 0))
    missing_line = label(apps, "", F["small"], P["t3"], wrap=True)
    details_holder = tk.Frame(apps, bg=P["s2"])            # Details: hidden until asked for
    details_holder.pack(fill="x")
    widgets = {}

    def mono_box(parent, lines):
        """Read-only mono text on s3 (selectable, scrolls with the wheel): the Details and the config entry."""
        box = Box(parent, P["s3"], S(8))
        text = tk.Text(box.inner, height=lines, wrap="word", font=F["mono"], relief="flat", bd=0, bg=P["s3"], fg=P["t2"],
                       padx=S(10) - box.inset, pady=S(8) - box.inset, highlightthickness=0, selectbackground=P["select"],
                       selectforeground=P["text"],
                       insertbackground=P["s3"], cursor="arrow")
        text.pack(fill="x")
        text.configure(state="disabled")
        return box, text

    def set_text(text, value, most=12):
        """The text, and as many lines as it takes once wrapped (up to most; the wheel scrolls the rest)."""
        text.configure(state="normal")
        text.delete("1.0", "end")
        text.insert("1.0", value)
        text.configure(state="disabled")
        root.update_idletasks()
        try:
            shown = text.count("1.0", "end", "displaylines")
            shown = shown[0] if isinstance(shown, tuple) else shown
        except (tk.TclError, TypeError, IndexError):
            shown = None
        text.configure(height=max(1, min(most, shown or value.count("\n") + 1)))

    def fit_height():
        """Taller when what is shown needs more room than the window has (more rows, Details, the config entry)."""
        root.update_idletasks()
        need = inner.winfo_reqheight()
        if state.get("sized") and need > root.winfo_height():
            root.geometry("{}x{}".format(root.winfo_width(), need))

    def build_row(key, first):
        _, name, _, logo = ROW[key]
        if not first:
            line(rows_box).pack(fill="x")
        r = tk.Frame(rows_box, bg=P["s2"], height=S(44))
        r.pack(fill="x")
        logo_tile(r, logo, name).pack(side="left", padx=(0, S(10)), pady=S(6))
        right = tk.Frame(r, bg=P["s2"])
        right.pack(side="right", padx=(S(8), 0))
        words = tk.Frame(r, bg=P["s2"])
        words.pack(side="left", fill="x", expand=True, pady=S(4))
        label(words, name).pack(fill="x")
        sub = label(words, "", F["small"], P["t3"], wrap=True)
        widgets[key] = dict(frame=r, right=right, sub=sub)

    def show_row(key, view=None, busy=None):
        """A row's right side and line under its name: a state (view) or a step of Connect all (busy: writing / waiting)."""
        wdg = widgets[key]
        for child in wdg["right"].winfo_children():
            child.destroy()
        if busy:
            box = Box(wdg["right"], P["s3"], S(14))
            rowf = tk.Frame(box.inner, bg=P["s3"])
            rowf.pack(padx=S(14) - box.inset, pady=max(0, S(5) - box.inset))
            if busy == "writing":
                Spinner(rowf).pack(side="left", padx=(0, S(6)))
            label(rowf, "Writing\u2026" if busy == "writing" else "Waiting", F["btn2"], P["t3"]).pack(side="left")
            rowf.update_idletasks()
            box.configure(width=max(S(84), rowf.winfo_reqwidth() + S(28)))
            box.pack()
            return
        view = view or state["views"].get(key) or {}
        if view.get("state") == "connected":
            st = tk.Frame(wdg["right"], bg=P["s2"])
            st.pack(padx=(0, S(14)))
            dot(st, P["ok"]).pack(side="left", padx=(0, S(6)))
            label(st, "Connected", F["btn2"], P["t3"]).pack(side="left")
        elif view.get("button"):
            b = Pill(wdg["right"], view["button"], lambda k=key: connect_rows([k]), min_w=84)
            b.set(on=ready and not state["busy"])
            b.pack()
        sub = view.get("sub") or ""
        wdg["sub"].configure(text=sub, fg={"ok": P["ok"], "warn": P["warn"], "err": P["err"]}.get(view.get("tone"), P["t3"]))
        if sub:
            wdg["sub"].pack(fill="x")
        else:
            wdg["sub"].pack_forget()

    def lay_rows():
        for child in rows_box.winfo_children():
            child.destroy()
        widgets.clear()
        shown = [k for k, *_ in UI_ROWS if state["views"].get(k, {}).get("state") not in (None, "missing")]
        for i, key in enumerate(shown):
            build_row(key, i == 0)
            show_row(key)
        gone = [ROW[k][1] for k, *_ in UI_ROWS if state["views"].get(k, {}).get("state") == "missing"]
        missing_line.pack_forget()
        if gone:
            if shown:
                line(rows_box).pack(fill="x")
            missing_line.configure(text="Not on this PC: " + ", ".join(gone))
            missing_line.pack(fill="x", pady=(S(6), S(2)), before=details_holder)
        fit_height()                                  # more rows than the window was sized for: taller

    other = card(page)
    other_right, _ = card_head(other, "Other AI apps", "MCP config for an app not listed above")
    snippet_box, snippet_text = mono_box(other, len(config_snippet(host).splitlines()))   # Show: the entry itself

    def copy_snippet():
        root.clipboard_clear()
        root.clipboard_append(config_snippet(host))
        copy_btn.set("Copied")
        root.after(1500, lambda: copy_btn.set("Copy config"))

    def toggle_snippet():
        state["snippet"] = not state.get("snippet")
        if not state["snippet"]:
            snippet_box.pack_forget()
            show_btn.set("Show")
        else:
            snippet_box.pack(fill="x", pady=(S(8), 0))
            set_text(snippet_text, config_snippet(host), 16)
            show_btn.set("Hide")
        fit_height()
    copy_btn = Pill(other_right, "Copy config", copy_snippet, "small")
    copy_btn.pack(side="right")
    show_btn = Pill(other_right, "Show", toggle_snippet, "ghost")
    show_btn.pack(side="right", padx=(0, S(4)))

    cfoot = feet["connect"]
    cbtns = tk.Frame(cfoot, bg=P["s1"])
    cbtns.pack(side="right")
    ctext = tk.Frame(cfoot, bg=P["s1"])
    ctext.pack(side="left", fill="x", expand=True)
    run_line = label(ctext, "Reading the config files\u2026", F["small"], P["t3"], wrap=True)
    run_line.pack(fill="x")
    label(ctext, "Bridge: " + (short_path(bridge) if bridge else "not installed - run install.ps1 (README)"), F["mono"],
          P["t3"]).pack(fill="x")

    def set_line(text, tone=None):
        run_line.configure(text=text, fg={"err": P["err"]}.get(tone, P["t3"]))

    def lock(on):
        state["busy"] = on
        check_btn.set(on=not on)
        connect_btn.set(on=ready and not on)
        remove_btn.set(on=ready and not on)
        for key in widgets:
            for child in widgets[key]["right"].winfo_children():
                if isinstance(child, Pill):
                    child.set(on=ready and not on)

    def refresh(after_text=None):
        """Read every config file again (register_mcp.py --check --json) and redraw the rows."""
        lock(True)
        set_line("Reading the config files\u2026")

        def work():
            recs, why = check_clients(host)

            def done():
                if not recs:
                    set_line("Could not read the AI apps: " + why, "err")
                else:
                    state["recs"] = recs
                    state["views"] = {k: row_view(k, recs) for k, *_ in UI_ROWS}
                    lay_rows()
                    show_details()
                    set_line(after_text or summary(state["views"]))
                lock(False)
            in_ui(done)
        background(work)

    def connect_rows(keys, mode="register"):
        """Connect all / a row's button / Remove all: one row after the other, each read back before it counts."""
        if state["busy"] or not ready:
            return
        keys = [k for k in keys if k in widgets]
        if not keys:
            set_line(summary(state["views"]))
            return
        lock(True)
        for k in keys:
            show_row(k, busy="waiting")

        def work():
            for i, key in enumerate(keys):
                rec = state["recs"].get(ROW[key][2][0]) or {}
                files = [os.path.basename((state["recs"].get(c) or {}).get("path") or "") for c in ROW[key][2]
                         if (state["recs"].get(c) or {}).get("status") not in (None, "not_found")]
                what = "{} {}".format(ROW[key][1], files[0] if len(files) == 1 else "{} files".format(len(files)) if files
                                      else os.path.basename(rec.get("path") or ""))
                in_ui(lambda k=key, i=i, what=what: (show_row(k, busy="writing"), set_line("{} {} of {}: {}".format(
                    "Removing" if mode == "remove" else "Writing", i + 1, len(keys), what.strip()))))
                view, recs, written, _ = connect_row(host, key, mode, before=(state["views"].get(key) or {}).get("state"))
                state["recs"].update(recs)
                state["written"].update(written)

                def done_one(k=key, v=view):
                    state["views"][k] = v
                    show_row(k, v)
                in_ui(done_one)

            def done():
                lock(False)
                show_details()
                if mode == "remove":
                    left = [k for k in keys if (state["views"].get(k) or {}).get("state") not in ("connect", "missing")]
                    n = len(keys) - len(left)
                    set_line("Removed and checked in {} app{}".format(n, "s" if n != 1 else "") +
                             (", {} not removed".format(len(left)) if left else "") + ". Restart them to unload it.")
                else:
                    set_line("Last run: " + summary({k: state["views"][k] for k in keys} if len(keys) < len(widgets)
                                                    else state["views"], ran=True))
            in_ui(done)
        background(work)

    def connect_all():
        todo = [k for k in widgets if (state["views"].get(k) or {}).get("state") != "connected"]
        if not todo:
            refresh("All apps already connected, checked again")
            return
        connect_rows(todo)

    def remove_all():
        if state["confirm"] is None:                 # first press: ask on the button itself
            remove_btn.set("Remove from all?")
            state["confirm"] = root.after(4000, lambda: (remove_btn.set("Remove all"), state.update(confirm=None)))
            return
        root.after_cancel(state["confirm"])
        state["confirm"] = None
        remove_btn.set("Remove all")
        had = [k for k in widgets if (state["views"].get(k) or {}).get("state") in ("connected", "update", "failed")]
        if not had:
            set_line("No AI app has {} to remove".format(h["server"]))
            return
        connect_rows(had, "remove")

    details_box, details_text_w = mono_box(details_holder, 7)
    logs_row = tk.Frame(details_holder, bg=P["s2"])       # under Details: the add-in's old Status button had it too

    def open_logs():
        folder = logs_dir(host)
        try:
            os.makedirs(folder, exist_ok=True)
            if os.name == "nt":
                os.startfile(folder)  # noqa: S606 - the user's own log folder, on a click
        except OSError:
            pass
    Pill(logs_row, "Open log folder", open_logs, "ghost").pack(side="right")

    def show_details():
        if state.get("details"):
            set_text(details_text_w, server_text(host, state.get("server")) + "\n\n" +
                     details_text(state["recs"], state["written"]), 16)
            fit_height()

    def read_server_now():
        """The MCP server's status (bridge.py status), read in the background while Details is open."""
        def work():
            status = read_server(host)
            in_ui(lambda: (state.update(server=status), show_details()))
        background(work)

    def toggle_details():
        state["details"] = not state.get("details")
        if not state["details"]:
            details_box.pack_forget()
            logs_row.pack_forget()
            details_btn.set("Details")
        else:
            details_box.pack(fill="x", pady=(S(8), 0))
            logs_row.pack(fill="x", pady=(S(4), 0))
            details_btn.set("Hide details")
            show_details()
            read_server_now()
        fit_height()

    check_btn = Pill(apps_right, "Check again", lambda: (refresh(), state.get("details") and read_server_now()), "ghost")
    check_btn.pack(side="right")
    details_btn = Pill(apps_right, "Details", toggle_details, "ghost")
    details_btn.pack(side="right")
    connect_btn = Pill(cbtns, "Connect all", connect_all, "primary")
    connect_btn.pack(side="right")
    remove_btn = Pill(cbtns, "Remove all", remove_all, "danger")
    remove_btn.pack(side="right", padx=(0, S(8)))
    if not ready:
        connect_btn.set(on=False)
        remove_btn.set(on=False)

    # ------------------------------------------------------------------ Settings
    page = pages["settings"]
    values = load(host)
    kept = pending or {}
    tier_var = tk.StringVar(value=kept.get("tier", values["tier"]))
    deny_var = tk.StringVar(value=kept.get("deny", ", ".join(values["deny"])))
    wait_var = tk.StringVar(value=kept.get("queue_wait_s", str(values["queue_wait_s"])))
    audit_var = tk.BooleanVar(value=kept.get("audit", values["audit"]))
    pause_var = tk.BooleanVar(value=kept.get("paused", values.get("paused", False)))
    start_var = tk.BooleanVar(value=kept.get("autostart", values.get("autostart", True)))
    theme_var = tk.StringVar(value=choice)

    access = card(page)
    seg_holder, tier_meta = card_head(access, "What AI apps may do", tier_line(host, tier_var.get()))
    Segmented(seg_holder, TIER_CHIPS, tier_var).pack()
    tier_var.trace_add("write", lambda *_: tier_meta.configure(text=tier_line(host, tier_var.get())))

    limits = card(page)
    label(limits, "Limits", F["head"]).pack(fill="x", pady=(0, S(4)))

    def setting_row(title, sub, first=False):
        if not first:
            line(limits).pack(fill="x")
        r = tk.Frame(limits, bg=P["s2"])
        r.pack(fill="x", pady=S(7))
        right = tk.Frame(r, bg=P["s2"])
        right.pack(side="right", padx=(S(12), 0))
        words = tk.Frame(r, bg=P["s2"])
        words.pack(side="left", fill="x", expand=True)
        label(words, title).pack(fill="x")
        label(words, sub, F["small"], P["t3"], wrap=True).pack(fill="x")
        return right

    def field(parent, var, width, justify="left", placeholder="", suffix=""):
        """A text box on s3 (no border); the focus colour around it while typing."""
        box = Box(parent, P["s3"], S(7))
        rowf = tk.Frame(box.inner, bg=P["s3"])
        rowf.pack(fill="x", padx=S(10) - box.inset, pady=max(0, S(5) - box.inset))
        entry = tk.Entry(rowf, textvariable=var, width=width, justify=justify, font=F["small"], relief="flat", bd=0,
                         bg=P["s3"], fg=P["text"], insertbackground=P["text"], highlightthickness=0,
                         selectbackground=P["select"], selectforeground=P["text"])
        entry.pack(side="left", fill="x", expand=True)
        if suffix:
            label(rowf, " " + suffix, F["small"], P["t3"]).pack(side="left")
        hint = label(rowf, placeholder, F["small"], P["t3"]) if placeholder else None

        def show_hint(*_):
            if hint is None:
                return
            if var.get() or root.focus_get() is entry:
                hint.place_forget()
            else:
                hint.place(x=0, rely=0.5, anchor="w")
        entry.bind("<FocusIn>", lambda e: (box.recolour(P["focus"]), show_hint()), add="+")
        entry.bind("<FocusOut>", lambda e: (box.recolour(""), show_hint()), add="+")
        if hint is not None:
            hint.bind("<Button-1>", lambda e: entry.focus_set())
        var.trace_add("write", show_hint)
        root.after(50, show_hint)
        return box, entry

    right = setting_row("Blocked tools", "Tool names, comma between them", first=True)
    box, _ = field(right, deny_var, 24, placeholder="none")
    box.configure(width=S(190))
    box.pack()
    right = setting_row("Longest wait for a turn", "{} to {} seconds".format(WAIT_MIN, WAIT_MAX))
    box, wait_entry = field(right, wait_var, 4, justify="right", suffix="s")
    box.configure(width=S(80))
    box.pack()

    def step(delta):
        try:
            v = int(float(wait_var.get()))
        except ValueError:
            v = DEFAULTS["queue_wait_s"]
        wait_var.set(str(max(WAIT_MIN, min(WAIT_MAX, v + delta))))
    wait_entry.bind("<Up>", lambda e: step(5))
    wait_entry.bind("<Down>", lambda e: step(-5))
    wait_entry.bind("<MouseWheel>", lambda e: step(5 if e.delta > 0 else -5))
    wait_entry.bind("<Button-4>", lambda e: step(5))
    wait_entry.bind("<Button-5>", lambda e: step(-5))
    Switch(setting_row("Audit log", "Keep a log of every call"), audit_var).pack()
    if h["autostart"]:
        Switch(setting_row("Start with {}".format(host), "Start the MCP server when {} opens".format(host)), start_var).pack()
    if h["pause"]:
        Switch(setting_row("Pause AI changes", "Reading still works"), pause_var).pack()
    Segmented(setting_row("Theme", "This window and Agent Cursors. Auto follows {}, else Night".format(host)),
              (("auto", "Auto"), ("night", "Night"), ("paper", "Paper")), theme_var).pack()
    label(page, "Each AI app uses these from its next call. An app whose own config sets --tier or --deny keeps that.{}".format(
        "" if h["pause"] else " Pause AI changes from the Agent Cursors bar in {}.".format(host)), F["small"], P["t3"],
        wrap=True).pack(fill="x", pady=(S(6), 0), padx=S(2))

    sfoot = feet["settings"]
    stext = tk.Frame(sfoot, bg=P["s1"])
    stext.pack(side="left", fill="x", expand=True)
    when = saved_at(host)
    save_line = label(stext, "Saved " + time.strftime("%H:%M", time.localtime(when)) if when else "Not saved yet", F["small"], P["t3"],
                      wrap=True)
    save_line.pack(fill="x")
    label(stext, "\u00a9 T3Lab", F["small"], P["t3"]).pack(fill="x")

    def save_now():
        changes = {"tier": tier_var.get(), "deny": deny_var.get(), "queue_wait_s": wait_var.get(), "audit": audit_var.get(),
                   "theme": theme_var.get()}
        if h["pause"]:
            changes["paused"] = pause_var.get()
        if h["autostart"]:
            changes["autostart"] = start_var.get()
        try:
            saved = save(host, changes)
        except (ValueError, OSError) as ex:
            save_line.configure(text=str(ex), fg=P["err"])
            return
        deny_var.set(", ".join(saved["deny"]))
        wait_var.set(str(saved["queue_wait_s"]))
        if resolve_theme(theme_var.get(), host_theme(host)) != theme:   # the new look: open the window again in it
            reopen()
            return
        save_line.configure(text="Saved " + time.strftime("%H:%M"), fg=P["t3"])
    save_btn = Pill(sfoot, "Save", save_now, "primary")
    save_btn.pack(side="right")

    def edits():
        """The Settings edits on screen (not saved yet), to carry over when the window opens again in a new theme."""
        out = {"tier": tier_var.get(), "deny": deny_var.get(), "queue_wait_s": wait_var.get(), "audit": audit_var.get()}
        if h["pause"]:
            out["paused"] = pause_var.get()
        if h["autostart"]:
            out["autostart"] = start_var.get()
        return out
    baseline = edits() if pending is None else None    # what the window opened with: any other edit is "not saved yet"
    if pending:
        save_line.configure(text="Theme saved. Press Save to keep your other changes.", fg=P["t3"])

    def theme_picked(*_):
        # a theme pick applies at once: it is saved alone (the other edits wait for Save), and when the look changes the
        # window opens again in it, on Settings, with those edits still on screen; the Agent Bar follows within seconds
        try:
            save(host, {"theme": theme_var.get()})
        except (ValueError, OSError) as ex:
            save_line.configure(text=str(ex), fg=P["err"])
            return
        if resolve_theme(theme_var.get(), host_theme(host)) != theme:
            now = edits()
            state["pending"] = now if pending or now != baseline else None
            root.after_idle(reopen)   # after the other watchers of the pick (the segmented control redraws)
            return
        save_line.configure(text="Theme saved " + time.strftime("%H:%M"), fg=P["t3"])
    theme_var.trace_add("write", theme_picked)

    # ------------------------------------------------------------------ tabs
    tabs = {}

    def select(name):
        state["tab"] = name
        for key, (word, bar) in tabs.items():
            on = key == name
            word.configure(fg=P["text"] if on else P["t2"], font=(ui, 10, "bold") if on else F["body"])
            bar.configure(bg=P["text"] if on else P["s1"])
            pages[key].pack_forget()
            feet[key].pack_forget()
        pages[name].pack(fill="both", expand=True)
        feet[name].pack(fill="x")

    for key, text in (("connect", "Connect"), ("settings", "Settings")):
        t = tk.Frame(tabbar, bg=P["s1"], cursor="hand2")
        t.pack(side="left", padx=(0, S(16)))
        word = tk.Label(t, text=text, font=F["body"], bg=P["s1"], bd=0, padx=0, pady=S(5), cursor="hand2")
        word.pack()
        bar = tk.Frame(t, height=2, bg=P["s1"])
        bar.pack(fill="x")
        for w in (t, word):
            w.bind("<Button-1>", lambda e, k=key: select(k))
        tabs[key] = (word, bar)

    # one size for both pages (room for every row), so a tab switch or a check does not resize the window
    width = S(560)
    state["views"] = {k: dict(state="connect", sub="x", tone=None, button="Connect") for k, *_ in UI_ROWS[:7]}
    state["views"].update({k: dict(state="missing") for k, *_ in UI_ROWS[7:]})
    lay_rows()
    root.geometry("{}x{}".format(width, S(400)))
    height = 0
    for key in pages:
        select(key)
        root.update_idletasks()
        height = max(height, root.winfo_reqheight())
    for child in rows_box.winfo_children():
        child.destroy()
    widgets.clear()
    missing_line.pack_forget()
    state["views"] = {}
    root.geometry("{}x{}".format(width, max(height, S(600))))
    root.minsize(S(500), max(height, S(600)))
    state["sized"] = True
    select(tab if tab in pages else "connect")
    root.bind("<Control-s>", lambda e: state["tab"] == "settings" and save_now())
    refresh()
    root.mainloop()
    if state.get("reopen"):
        run(host, "settings", state.get("pending"))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    host_arg = next((a.split("=", 1)[1] for a in argv if a.startswith("--host=")), None) or own_host()
    try:
        host = host_name(host_arg)
        if "--set" in argv:
            pairs = argv[argv.index("--set") + 1:]
            changes = {}
            for pair in pairs:
                if pair.startswith("--"):
                    continue
                if "=" not in pair:
                    raise ValueError("--set takes key=value pairs: " + KEYS)
                key, value = pair.split("=", 1)
                changes[key.strip().replace("-", "_")] = value
            if not changes:
                raise ValueError("--set needs key=value pairs")
            print(json.dumps(dict(save(host, changes), host=host), ensure_ascii=False, indent=2))
            return 0
        if "--dump" in argv:
            values = load(host)
            print(json.dumps(dict(values, host=host, file=settings_file(host), host_theme=host_theme(host),
                                  drawn_theme=resolve_theme(values["theme"], host_theme(host))), ensure_ascii=False, indent=2))
            return 0
    except (ValueError, OSError) as ex:
        print(json.dumps({"error_code": "bad_arguments", "message": str(ex), "nothing_ran": True}, ensure_ascii=False))
        return 2
    tab = next((a.split("=", 1)[1] for a in argv if a.startswith("--tab=")), "connect")
    try:
        import tkinter  # noqa: F401
        has_tk = True
    except ImportError:
        has_tk = False
    if has_tk:
        try:
            run(host, tab)
            return 0
        except ImportError:
            pass
    # no tkinter here (the embeddable Python): another Python with it, else settings.json in Notepad and the CLI for the rest
    if "--no-relaunch" not in argv:
        other = python_with_tk(host)
        if other:
            subprocess.Popen([_windowed(other), "-I", os.path.abspath(__file__), "--host=" + host, "--tab=" + tab, "--no-relaunch"],
                             close_fds=True, creationflags=NO_WINDOW if not _windowed(other).lower().endswith("pythonw.exe") else 0)
            print(json.dumps({"settings": "opened", "python": other}))
            return 0
    path = settings_file(host)
    if not os.path.exists(path):
        save(host, dict(DEFAULTS))
    print("No tkinter in this Python: edit {} or use: bridge.py settings set tier=read ...".format(path))
    if os.name == "nt":
        os.startfile(path)  # noqa: S606 - the user's own settings file
    return 1


# --------------------------------------------------------------------------- pictures (PNG, base64)
# The window icon: the T3Lab mark (T3 and the orange dot of the wordmark). 16 / 24 px (the title bar) in the window's ink,
# 32 / 48 px (taskbar, Alt+Tab) on a dark rounded tile so it shows on any taskbar. Replaces the old black T3 logo.
ICON = {   # (night | paper | tile, px) -> PNG base64
    ('night', 16): (
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABZElEQVR4nNWRv0tbURiGn++YhIqCMbmDtuLiIkJBRDoUQYdiFxcH"
        "hy6durgpuvk/uAlOhZYu/Qtq6VxKoQiFqjRLfwiC3HNzr1A0xJz7OkgkDcbdd3w45z3P9x2497F6vf5YcpOdULLfZq0i9D3qwFm1"
        "Wv7UXVCQeClp83+sd5Irg5Y63joCproLXJ6HbclmgWPgVLJZ57QVQvFVCDYBvL220sc7Z/E+rXmf/u1iy96nuffpZ0ml2+65O1ux"
        "J0ATmPA+e3rriU4D4EEUDY+3mSQDikmS/QKOomj4WbpWLl82Wos5HI7s/vvR0yBJshXv0xdm1pSIgVGt0HfZaH0B3jv4Hq8Ozhd6"
        "FUj5hplNx3H200xjYLX6UP8o0P5yh1joaSC510DJTN+AqsSbytjFCbAPIGiG3O3d7CBJzp6bBVepVD60WRxnM85pWnIHUTT0FeB4"
        "nf7S+cBcKITaw53Gn14C9yhXTmWaztox4sEAAAAASUVORK5CYII="
    ),
    ('night', 24): (
        "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAYAAADgdz34AAAB/UlEQVR4nO2TP2gTYRjGf+9dtK1Nir2ctQUPHQQLiuhUF8FO6iwu"
        "DiLokAxFOoigg+DUqegiGQVB7KCboKCToEsnFVoURAlITS5N2qY9UHOPQ1JJsNFDOpU+2/u9z/v8GT7YxpaHlUpLBx1H57oRJF6C"
        "0mY2tqGANR5ms9lit/uU48RHgamuCcyuSwyDJjcO4M4C3Q3M4gXJedGax4AMsAa8bhrwSbIqaJ1jwDjgtBpE3cT/QBjW3oRhVWFY"
        "fd+ds3ijxVEYVp9Isr9pOondgUpl6TTY7eZk82bxJTPTphiUy+URKZ4BXAAzFTzPW/nXXWID3/cXzPQIWAYaEnfCsDa9aQZmJs8b"
        "zEdRfRh0tfnGRK1WG2znFSfp+y+DdZMgCKI4tnetJ7fRaIwClPKZk6Vcer4nSq+Vc5nPpfyuswCpJMKVSvWWxGEzfclmvWuuG3+X"
        "mtkkt//jBD380GNgD4DQfuTMLF0eOJCoQRzbCeC8ZFck7QR3X1uvlYGf/YfWxduQiVKN44kamGkWOAPsrlRqz4DR1iqKouW3O2QZ"
        "A9H8hL+Rcu1rogaplE0DH1rjODDSNOZmEATRcKFeQtztCIU98O/V5zocy+XFC2ZOAPrm+4P323fFYrGvtzdz0UxHQKtxzNOhIe9V"
        "x30ufQrTsVjM7S2sPk8SfhtbAL8AiF7KsvhfFlAAAAAASUVORK5CYII="
    ),
    ('paper', 16): (
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABXElEQVR4nNWRP0tbYRSHn/PeGAgGDb3vvSGaLYv0D0iRDsWhuHRx"
        "cYijk4NuljrZfoZuXYWW0q/QFmeRgrhJMVNtQExuknZSCb7ndOkFFQ109Dc+/M4D5xy495FqtfpEVWeuQtXoZxTpmJlN5ywE+TMY"
        "dHduCgoh2ArI5jWr6CdVq4As5sw5+wE8vClwoO9A58DaQAd0LoTCG+dkNYqkIcLHf91vI3fxPm15n/y6yuI4XfI+1ThOd+FR8bY5"
        "N0rqnDwDhiI0vO8//29BlnW2er1kAgigbwF+b1Qq3bXy8ula+TFA4a7hJEmaZm6s1zv8DGkG1KxJlF1c7gEzDjRbLy/cKTCT12Cz"
        "3vsjEepAazBZqgH5yx3GixEryDZQBLdvRmzGhwf18xPgAMBgGNR9lbyepulLM3NZln3Jmff+qYjMqrrDfr/zHaD9ilLxbHw+FEJr"
        "6v3F8agb3pP8BRbqdfUeTJQ5AAAAAElFTkSuQmCC"
    ),
    ('paper', 24): (
        "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAYAAADgdz34AAACAElEQVR4nO2TP2gUQRTGf2/28ufMXU5hdpPAiRaCgYhoFRvBVGot"
        "NhYiaHFXBEkhghaClVXQRq4UBDGFdoKCVoI2qVRIUBAlh8Td5UTz50K8nWdxF7hgFhdJFfJV8833vffNY2ZgFzse4vv+Iec4l2oQ"
        "fQW5gmoyvpWumjxqNBoLafU55+SoCHfSDKpyXcQNi8jU1o6eWSA9wPNYdI6XHT4OFIFV4A2AMfpZ1fwA3fAIMAEYAM/TZlrzv+D7"
        "wVtrA7U2+JDuGbrR8ajvB087gakwmdOBIAhOq+rtNpP5JGldAnRbAqy1I84xA3gAItQajcbSv+oyB8RxvAg8Bn4Biaretdaf3rYA"
        "QOM4rPb39w6r6tX2lkyWSqV93aaFKfL/GwCg9Xq9aQzvO9zzvL5RgLBaPBlWCvN9zcJqVCl+Cat7zgLksnS1NrgFMgb6NY7Da0li"
        "1o1p362IDHyapI/f+gTwARQ9gJqZn5cHD2ad4AToeeAKjPV6nit3aUuDrYHDG827UGzmkuOZJlDVWRE5A+y1NnyuKqMdqZnP97xT"
        "laK0n+umP5Hz5FumCVqt9WngY5vJBDDSWd+s1+vN4dpyiHKvu0aQh/b+8tymRGuHLqi6/cbwPYqiB91auVzOr62tXxSRI8AKuGdR"
        "FL3u9kSVwilEjzllbqi28iLL4XexA/AHk/y05dwZ0NoAAAAASUVORK5CYII="
    ),
    ('tile', 32): (
        "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAADCUlEQVR4nMWXT2gTQRTGf7PbrYRE0pA1ShRq0VihvdiThXoVW0Qt"
        "6EEUD+pFqUdPPfQPtLdGejBSqCAKgmgOiqh4KGJtSxG8VBvU2EOtlaalxoRUs252PNjUSjbaxDb5TsO+efN98828t7uCVfD7/bph"
        "mJeAw8AewMX6IC4lk0Jwa2Ehdh34kQ2I7MDr9R0TghuAe51I8+GNELJ1fn7+/YqAZfIwoGwweRYxVRWNc3NzU4rf79eXd14qcgBf"
        "JiPvAqpiGGYbG2+7HRq8Xt8pBThSBnIAhOCMAgTKJQBEg8L6lVoRkJ5SXjxbVNg99HiqcDo32yakUkm+ffuOrm/JiVmWyezs5/8X"
        "0NHRyaFDzbYJjx8/Ynx8nM7OLtt4fX0dpmmuWYDtEViWzJtgWZJMJpM3LmX+XDsIXfflzWhqOsDg4CAAra2tRCKTOXNaWloIBq8A"
        "EA7fo729vSAB/7iEv7XZ7ay2di89Pb0ARCKTdHd3F0S+BgH54XQ6CYWu4XA4kFLS1xcknU6XTsDS0hLDw89JpVIADAwM0NzcUjoB"
        "Ukq6ujppbNxPKBRCVVUuXLj4xxyHCi7t7+vYlmEhIgzDIBqNAlBTsxMhBAJJR4PB8RoTATz9pHJ5vJIflshZoygHzp07Tzgcpr+/"
        "HwDLsgDQNA1VVWneYXJimRzg4PYMJ3fZ94aiHKiqclNXV08gEMDjqSIQ+PU+SyaTmKZJwG1TMW7Ldq2iHBgbGwOgsnITQ0PPaGtr"
        "A2Bk5AUAb+O5VkfiauECVtf+6vHo6CjBYB/pdBqHwwHAxMQEvb2/esKTmQpuRyswLbAkPJyu4M6Uvdl/7YSaprF16zYAZmc/rZx1"
        "Fi6Xi+rqnSSTST5+nM5pVpoiUQV8z+Q6siYBpUDZvwcUIF5G/q8K8Kp8/CKqSClvlk+AvC8AVdd9L4F9pSUXXwxD260AGUXhBBAr"
        "IbsFnEkkZhYVgFgs9kEI2SQErzeeW3wBcXRhYe4hrPo7Xoam676zwGkQdSA968SaAPEO5APDqLyaSMwsZgM/AfpfDNI8q06AAAAA"
        "AElFTkSuQmCC"
    ),
    ('tile', 48): (
        "iVBORw0KGgoAAAANSUhEUgAAADAAAAAwCAYAAABXAvmHAAAEv0lEQVR4nN2ZS2xUVRjHf+fMowgp06YdxhZMsQ8jgULSaNKFDRhe"
        "cadAVxZ8hEdcYIhBDBQbIXHhghViIJAYExISQiO4MEYlii5cIEXbxFoao6Gdlpb2th3UdB73HBft3HbsdO5tZ6Z39Le699zvnu//"
        "ncd3vrkjmIdQKFRvmnq3EOzQmipgFeCdzz7HxIF+IejVWrQnEtGr4+Pj4+kMxb8bQqHQk6bJB6D3pHvuEhEh9MmHDx9+BJizH6QI"
        "LCsLbROCq6BLl1Sec24qldhlGEYk2WAFMCVefw74XJHmnA6lEs8ng5AwtWymRr7gxQM0SOn9hOnBlwDTa75Ql006XgwGQ68DiOls"
        "8zOFs2GdMuD3e+ukaRZUtlkIldFoYpcUgu1uK1ksQrBHas1at4VkQb0Egm6ryII1kqUrD/KBT7qtIFv+8wHYLp/KygqktF9lSiUY"
        "GBgkEAhQXLwyo63WJuHwgHOVGbBVdvPmNwhhf0xorVm37mmOHn2b5uZmW/v6+g3E43FnKjNgu4SciJ9t59zekZkttgHE4zFHHSXt"
        "JicnbW211mjtqFtbRHn5KsddtbS0cPLku9b9wYMH+e67Wxnf8fn8XL58mU2bNllt7e3XaG1tXYTcOegFZSGlVOrbWs1jOUNbW1uK"
        "+O7uXzh9+vRC3GYkr2l03759KRt6bGycw4cPE41Gc+YjbwE0NjZy7Ng71r1SiiNH3qS/vz+nfvIWQFNTE17vTJaWUtLW9h5bt27N"
        "qZ+8BXDmzBlu3LhBJBKhr+8+ADU11Zw9+yEbN27MmZ+8BaCU4sSJ42zfvo2dO3fS2dk55VBK9u8/kDM/ea1ETdNkYmICgI6ODmvk"
        "GxoaUuykgBfWJHgmqPBJTZfh4dM/PMSU/Wm3ZKV0JDJhXZeWliKEQGvNYx44/9wkzwZnUvKutSYv10peu1XEaDRzEDkP4NSpUwQC"
        "AQB6e3s5d+4ckHqGeDwe/H4/0WiUV56Kp4hPUrtS8VZ9jNYfizL6y3kATU2bqaysAKCmps4KYPnyFZaNaZrEYlOlx+bHzbmdTLOl"
        "wv6gzPkmHhsbta6rqqpYvboSr9dLY2Oj1W4YBnq6GFqeYQhXOPjMlvMZuHOng/XrNwDg9/u4fv0zHj3605oVgNu3b1vXvz0S1AXS"
        "93Vvwn4T53wGLl26iGHMzEJxcXGK+FgsyoUL5637j+9502YbDVz81X4Ksizm5toMDw+zd28Ld+/+NOdZOBzm0KFD9PT0WG1dhocD"
        "3xfRMzEjJfy34MgPRXwV9thqWlA5vWzZMsrLZ77CDA8/IBab/1dVdXU1tbW1+Hw+BgbCdHZ2YZrzb9qAHzxCY9ikzlnoBQVQgCzs"
        "90Ah8r8IIPtPA+6RkFoTdltFFgxKIXSX2yqy4L7UWlxzW8ViEUJ8IUKh0ArT1L1Ahe0bhYXS2rNBDg0N/QWizW01i+DK6Ohgd/LI"
        "E8HgqnateclVSc4ZUSrRYBhGX/Ic0KaZeBXocFGUU+Igmw3D6INZB9nUP99qC/C1W8ocMAJyx8jIg2+TDemqJk9ZWfANIcT7QOYP"
        "/UuHAq4olTieHPkk85Z9JSUlJV5v0R7Qu4E64AnAn1+dFnFgCPhdCPGlUrJ9dHSwO53hPxj8nKLcvvorAAAAAElFTkSuQmCC"
    ),
}
# The ribbon / toolbar icons (Agent Cursors L2, MCP Connection T2, Update L2: ink + T3Lab orange), 16 px, light ink on Night
# and dark ink on Paper: the Agent Bar draws them in its MCP Connection and Update pills, so Archicad and Tekla (no ribbon of
# their own) show the same icons. Same PNGs as the add-ins' Icons/mcp-<name>-16-<light|night>.png.
PILL_ICONS = {   # (cursors | settings | reload, night | paper, px) -> PNG base64
    ('cursors', 'night', 16): (
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAACE0lEQVR42rVTPWhTYRQ9973XEFKTkAzVpVi0KGgHC4KDQxUXF8Ul"
        "wclBXAQdBQfhGVwc7GBFF7EdOgh5g7j7U1BQoVAFEQd/UMQmtOnLS1/ea/q+7zsOJdXaRnHwTJf7fefeA+dc4B9A0qnXm7tJCkkB"
        "AAsACIjrrtU9iCIiaDSQAdR5ESEA2fyxWrJZhd1r0MKCf9T3W/O12vL2DQ/Nu/uKnDw4uGGYO+awWrJJyuJicKjVak/5fitst2M2"
        "m2Gt2QzHgyDYKwAQ3d4/aFvOKwEfS6KmnIvvnoqAXVW1PefS2eHD2SQxJyxLbmjNk7bNt7lcriWslmwpe7p9c+R+pth3Oml0YLSe"
        "g+K0pvH6L3/41lW1tPQxr1Tx1sBA4Uy353QL0fpO0tClTqzQ78ioOBiNI31lpTL0kIrTL62hZ4XCruUgCCZIWgAoImtWkBCvDOv4"
        "geG5TJ+MxLFS1MbKpsRGSoCOxkqkZ9WqupQdr8/QhSUVmHUbcXXMLnvQosykTSNItIg2jCL1KPJXr0VhckoZOatU+rXruutkdL0k"
        "ISJg6O7cQWXeZ1KSD2P1JH/9+7G/hcsCABGQVdjbKl9q1OaBlQKh+JwuLLpIswqbPYL2s+mtJRI09xhr0TSzUoGZAZSUoX+VveUA"
        "8aABIPtp/oUfqDdM8BkAjmBr4mYF3aPwoIXmApl8BYBem/8v+IfL/B0/APIWGWDPEv2tAAAAAElFTkSuQmCC"
    ),
    ('cursors', 'paper', 16): (
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAACA0lEQVR42sWTsWtTURjFz3fvSw1J2miQRhtisa4uIjgJbRHcFJcU"
        "QergpIK46CY8SzdRB4UOhdZBROgb/AfUZFBEqNSCiBbUoZq0oqZtkr6Qd+87DmmMgVRx8gcXLudyPg6H7wL/xLCTzWYPAJCtAwUA"
        "BMR1m/dtEABIpb7EjMGFpqWpdcA5aOagt5uSyQyODgzsK/X37093TF671ZfqYSMeu1Jfbj3kXThTb0HPQ5jJZI4A+jyJnIjESa6K"
        "4AFppgUAvk9GsxGtX2rIk9DyXuJaLS8CAgBz0Mffp6NL69HeRoMnRHBTKXUyDBtvisXihnAOWsZgf1xPPNyVVKerayEYYIFW7gc0"
        "3u4b/udWqsNDQ8miH9wtlZbPtrR2cRZTm+XQ1n1Yh3IornFbG7W4cTkxW7kUH80Pw3n1cbziEHe2fPKrAwLi5aBGBhMLCQcHa3UY"
        "WqidEdGRiIANouxzvhHw6t6ZWoEulEwgbCdwocc8WGU520MRGoiyYMXn429rdvJrhaeCkOfqxnkNtM3tBISIgKsXY3uUyLteRyXX"
        "fT5NT1eP/W21FACIgMxBp6c2V2yARzscoTF8RheKLqLMQXObResQCYiFzNTrFBOqeZlAWCjAiAf7e+yuA8SDBYDn5eqLlQ0uBib8"
        "BAAjI92NXSGbnXwYTxxdOpPqw3+Df/6ZHfwEGE7jQWyTB8kAAAAASUVORK5CYII="
    ),
    ('settings', 'night', 16): (
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAC0ElEQVR42nWTzYtcVRDFT917X7/udKd7upsxMARHcTUi0cxKEZHZ"
        "B4XgV3DjfxBwpRtdieBGwaW4DEqSRchKRHDlZkDFuMiqwZmY0enX7/V7rzv9vu69x8V0wvh1dnUoqqj6VQFrTSaTAckRyTEAwSmR"
        "/Fv8Ly9J0vfKsr4/m83/mM/z4yxb7qdp+hRJIakBIIqirTxffbZaVTem0/jKoyJJkgyiaJ5VlWWaLhjHKUlyNks+WCeZw8PDThTF"
        "v5BkWTYkyThO3wIApbU2AIuiKNg0jffeN87Bi4giKSJiz5wZPNvt9i5EUdIsl8vSWliSbwOAWU8RkHQACMABUKQ0IkIAqCp3JFJU"
        "xpjQWgtjYAB/AACm3+8v4jg72Ng4e9FagmSgNUD6C8fHx72qqlwYqlf6/X6YZVnd6/Vaeb78CWh/TFIEAObz+RNh2LlSlmXLew9A"
        "drTWr3nv/vQeLgxb561trlpbf9vtbgz393/4cW9vz/4XnRNEr0PPouRoOk1eSpL85ek0OSCpTiHUD+koAOD162tDA2Igt7qOplV3"
        "gsBYa71SYk43EBEnIg4AhIAIwO8/hHkxeHK38K0szKOnl5e/3Gk/d+mdcrXoam3OOeduAryrlEK73a6rqvhqOBz+JiRk9dH5Lan1"
        "7UC4uypd3W+r1vzevVe/e5ff7J2bhSLmi/F4482m8RARGCOI4+zn8XjwvBIB7Ure77Sxuyxso8hW/sBWdmvn7hvPqHpzc3MByK/O"
        "wWVZVqZp2qTpwpJ+O8/zswoAxPltFM6Kp2usb9qCMFwkI0Dj5JgYrP9DA9AiogE0j5boLa9BaHoa7WFHBcvS3slUcIdsjIiQpNca"
        "SikVBEGgOp2OANJxzllDQkSOvo6vPia9QC6XNe577z95/NPfC75wQ5OULMuu5fmDS0qpbWutJ73XWj4fjYbZCdd/vO//eEJyTHI0"
        "mUwGD82/AClvvnzTp/F6AAAAAElFTkSuQmCC"
    ),
    ('settings', 'paper', 16): (
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAACpElEQVR42nWTTWvcVRTGf8+5d96YaZMpxtDJhNggSLuokIWIm3wB"
        "saAOpQriFxDBhegnENyJS3dCqVDpwpUIogF1p4UqlmymHYZMrBLzMqSZl/+9x8VMqgR84PBwDpfLc85zjpij2VxfqNcnIeeswWDw"
        "N+D8C53Jn9QEcPHi6gdm9o57NpABvRD8Rr/f7wIGpNXV1VZKeh+04s6d3d3eLUBhfX19ISW/Y2ZPgRoS9RDCSkq+NxwebsFmaLdT"
        "JSV9H2O8Bn7FzF5rNBrbw+HRbzYajSJw4jNkd5/O2WYytwr38LyZXS2KYuqeR+CFu94EiADulCRP4A4kwCSmp33nPBlAHEuqgCMp"
        "Aj0AW1xcHIL3zGI0CyWzUJUsuOvq0tJSo91u16D0Sgih4u4TyUop5V9C8I8ACWB5ee2ZGLnh7uW5ossSr7vzh0QCtd39Xan4Rio3"
        "d3Ye/gwUTz4465V3CCs/rvbduR5CsJzT54NB/xKQ50/DnJMBdDoEIJwardtK46SJmcWUUnZXPLMDaR7IZzL8u03iCxvnN/ZP/HCl"
        "XFx544fFy9/ult+O8jqw7M6XEvcBJE2KgluPHvUeyh3tvVdrxSJ8FaWN47FPzpdUrobimj659PVLz6XKg6OTz2KM191nHUhGUUzv"
        "NpvnXjQJz6Pw4UJZG0ePfeqZ8t6xj+/+Ge/D75OftreHkv/qnlPOaZRzmuZcFKC1g4ODcxEgJ197PFKRM2maoRaoLAYunI7EndJ8"
        "xgEUQJJ8ynzPKQpuRifWTNWnKyodjbgXx8N7m5ubEXBJWZJJKs1ZQK1arRbRHUnHXzx4q66a8epfY+1MU/r42ducdDpbAVAIfjOl"
        "9DKwBjmDZXf/tNvtHoqZ99L/nOt/81ardcHM/Pi4nPb3u4cA/wAIkE2pyl/n+gAAAABJRU5ErkJggg=="
    ),
    ('reload', 'night', 16): (
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAACWUlEQVR42q1Sz0tUURg9332T40gMohYhmCEYRISrIBchtVD6Ayy3"
        "LdoIuZNoNWERErZqH61fYNsI2uZepB+2sZqY8d337vsx780oM++eFjnjKLTrrs6F852P75wD/K9HUrmu6xjTuJYk6YMoiq6THCN5"
        "5hRP/iVQAADPC+6QZBynjOM0McbMdBd0h0mqE8OuSwcAajVvKcsOdJJk7HRI7QUu3UXHdV3nmHuMu5sdANA6vJ2mLdtqtam1+RCF"
        "8a+f5AgAcGdnAAB8P7zfbre/GWNu9mZJCsmi55mvJKl18BQAasHhVW91bNpfm74CUSAgQRCukqTnmc+7u7vFnh9BEC3kOal1uN27"
        "Eyhka1M/ssrk3n7l3NmuT9oPt/Oc9H1/HgCOzOCsUqAI34oIo5fzI9mTqU9Dyl4cEk6WDgc+RpUbIyLSQW43lQIBNdsTsBajAATW"
        "/iYpRRWXC8w3k0anGTfz5oDgXXGQZZKiJK+SEFJGAaAAAEohAEAoNS4iBJw9IF+PV8cfgcTgi9o6UAceC3zfjIuAIgz6TpAtayEk"
        "7pIQuh0n2Zgbo+UwcwwnG3NjdDtOpVJRgCxaCwHUVq9ZJIu+300hfNaNOFoZXTYro8vdv9bB86MUvvRS6O9Bo9G07balMclrY8wM"
        "pAhIEcakM0EQvel0yEYjs2EY3urvUA/UasFSmrYSkkzTA+p9XdeermfZAUmy0WgmtZp3r7+90t9IEcmr1erlcnn4obVcyPP80l9v"
        "C3uOI+/juPlqYuL89y73hEC/yBEutlqtCwBQKpXqInJ4mgMAfwA3a8FLy42P2gAAAABJRU5ErkJggg=="
    ),
    ('reload', 'paper', 16): (
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAACgElEQVR42qVTTUhUURg9373Pppz3Bh2NmvvejArPxCFobRCFQbRr"
        "NaGLqLA2LooW0a42Eu6kTWSboEUQkS2LMCIXCuEmFEsQ829GLYzMmUmdd+/XYubJy5bd1bmcc+De75wP+M8jI1gAEJ7nHXechgvx"
        "uCMdJ75bLHZUgFUT0RH2maJYB4H0iMRjKeVHorp5113LRngCwFGfiLwkUMrrkRJPmRlEBEF4M3QyP13jTc0c4r+/4bqZbtdtMa7b"
        "ykpl3iqVWQa8JABks9kDAKCUd9XzWmdTqfSp0CsAGN/3Y8bwQyEEGcMDq4Wlc5u/+fz27W9NX2/anTMzM7sMECCahZDHiDDs+34M"
        "gBEAuFTaPmNZVkcQ6KnC6uJdBlD8sTxbrBwYTTBer/cftgng9valoUqlMiWE1Vkq7ZwGwLUZUBcRMRFeCICn+xLJ7zfs8ThRph7U"
        "gqD8bjyXSI59QCDAI0IQE1HX3hCJ0ASABEyeAYpblDhIGNksm/LPsinXCXrVWE8JBogkrVTT4CYAsACAGRsAOIBQALhteHMBwGDh"
        "WvyOMUDyUXEwnLgxUEKAAdqIxMgTzEzEuMgA5XKQk712s9bUoDU1TPbazbkc5L2qPmcMEzNP7DXL9/1YKpX+kk63sZvKDITEyhW7"
        "f+mS3R/elcrcT6fbWKn051oKRLUeaNfNdAM0SkSktXkihHiQzy98qnak9YQx5paU4jIzM4Cz+fziewCSImXSSnk91RpbjtYaBLMO"
        "BpjEESkltA62mPl6obD8PPSEy8QA5NbWrynHib80hgjgRgalGHQIwLwx/IxI9xUKK2Oh+Z/NihK+78eKxeAoANi2tTY3N7ezXwMA"
        "fwDxkPt2kOx1SQAAAABJRU5ErkJggg=="
    ),
}
# --- GENERATED by scripts/gen_settings_logos.py: do not edit by hand
VENDOR_LOGOS = {   # (app, theme, px) -> PNG base64; theme 'any' for a brand colour
    ("claude", "any", 18): (
        "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAABmJLR0QA/wD/AP+gvaeTAAAC70lEQVQ4jX2SX2jVZRjHP8/7287ZbLmMMosuTCb7"
        "lym1unAFiSmIYRGeHWc39gckEVsYO5OQTl1s8xTtxgs7F4MKYnOBYhcRhVoioklGMDrn2OhCmYpuQ0TPznZ+77cLPbKznfpePjzP5/l+n/c15imX"
        "iA8I3gzMr23oH/kbYDQZq6vOu9S0BR890//t1PwZADe/INQKPBri3i/Vgmm3SfBetXxzJUhFkDfXe5fHW3/2bF8CYNiTAH4mzABkurdtySbi+VxP"
        "R2cZ6K+ebS9nuuOpf7pef6i5f+gk4jDwQNQX99y1qaWgy60DI5OZfR3tZhoGajzUl0B2b8N+M30KjJn3WwPHZBGXAWYKFjwVxQ9IejhQ1S5vxfPA"
        "Y8CJ8dprG9clTxYBAoAdrWvPRBYVnMGrmO0QNgZkgVcCU9FEi8EfMp8AGoHxIIxseK732K0yRyVlE7EXDTcoWGnwo2ADMAFcBy0BexwInffrV342"
        "8svc2TIQwKUPYrX5iOsV7Kn0GMDXckqb3AtIa4BViCuWTXQcxEyGpry3SQc3Ede90WBGH1BTAQZwG+wC0lkzHasS9pOJ1V5WZ9AsZ1GTFhlEKjgO"
        "QceFHXHOfhd20xFONPSN3FgQDSC7r7NJ3qcMNgLRchcMYTyPeLoU3dB35cfe2/kI1f5jxE7gZyAPPAssn9P2a6RQeA1gNlrTjvxLHnfxPijXHX9D"
        "xiEwJ3yXw3mhQ2b2oaR3gdCg0cNvZiyTt01NqaHx0rwDyHRveVDGV4jjQVjdEhBcEPpSaJe8qoBxb363YLGDMfP6wUyncj3bV5RAC240lojVF3Hn"
        "BKebDgy/nUnEB03MNqaGd2YTHV+AdUlab84tRfrk1lT9qrZ0enbBPyniBoEbi2vv7L63qQ3jKsB0GN0P5MxsoLF/aNi7mfa2dHr2frS5MulipFDY"
        "/ETy+zujyVgd0IK4BrD6829uA3HMjgI09x2Z+M9oczWajNVV5d15Ob3T1Hf49P/1/guk0TZCl9c+TgAAAABJRU5ErkJggg=="
    ),
    ("claude", "any", 23): (
        "iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAABmJLR0QA/wD/AP+gvaeTAAAEGUlEQVRIiY2Vf2iUdRzHX5/v8+wXJRWSziA1tdtM"
        "jDJ/gIlikRSEMG3ubkqthIj+KCR3t9k/R6LtJjIKohK1UaZul2CRSrZIiskKtcLc7W4wSVA3U8+C3J13z/fTH3cbt3mz3n89fD6f7+t5f958Hx6h"
        "iPqaAk+J2sMKx6sjHS8U9vqba++36mxy1YvMjkT/KnZ+RKZYUdAXgUkCa2Mh/9LCnlqzGdVmD+O/ExjALVZUtUcFeQnAwW4CTo720HkgWDF/jNTO"
        "hxvKMzeHAxZ7sro1Gr+j86pIZxT4PgeTmkRT/ayCvaYA2IzEAM6Fa0vTw8NfqrDXiPP5bc7PhxvK0zdTbUbsxYsVV1okfCIbw75pMGcAV9U2Aa/m"
        "2ExBuT535/4LCpK46bQjuiq3sQ4Vwg3ArXR6poi+psjWaanKrnONtZVzI9GzCLvyYTT0N9bNVhCUStBfBTQRXNeEaCD3TpJGeaMQLiMPfaF1OwR5"
        "K1fTy8ZqAJdea00/cA/wadbakGvMZZSdakyXqD2SN2gFWe2LHDxym3OA6khno0WfAwZBplljvrOevA7Smh9Z74izLL/JNVH7WcH51vHgMc5HFGuu"
        "mexo6XuqrM+XfgIWk4ukG+FJIAWU5/snL1UMrVgZPpH9T/hoTEH/ahH9GKicaAbIeg6Pl3n274w6i8WwAHQ+yjyFM9IXXLfSMVJiIelgk+k01x9p"
        "iyYFNNZcM9l4pR8g1E0ATwE3xhlQoBeRPRIP1f0MLCpy8AZwCRgClgJlxegCSRW6UbpF9FQK9/SjLfuTAKK1tU7CRyXWnWQ1e5exzr2Ilqpwd97H"
        "AwKRYnBRfkfoUuRPFTxRzaB6DZErvgF7fMLMNRw28VRvg6hsBabmy86YGfhEkBJFlwtMH4c4VvTzjwf9TyeGY6dFZQ/CVUXbAANybVwka7Dsqo50"
        "zHCxM1TZoCofAb8APWOcD2wJTM143ocgNUBaVbYBx0T0B+AbFblPVMuAJTk2MWAmqvVVrZ2Hx5scdd7fWLsi49mzeXCPMXZBiXjvG9H9KFezt+xG"
        "Ua0S5BDCvrz1UyCHEPmiL+jfOCHcM+Yx4Loqm3wDdtmcd6OxLKZd4SHE1rvGNUClxQ56piQkkETZYLH7UN0qorsSIf/mcbEVVzzk3wK6DeTtqsjB"
        "7X1NgWdF7TFRs8rXeuDbRLDuZRX2KlxwKtz5+k92uRppR7SpqqVj9xjnhUoEA8+AviOiX/kqqlsAjHoLATzJDgI83NrRjnJUYLpNZbf5dnR87eIt"
        "8Aw9I5zifyKxbQI/VqTVLy1hC6DIQgDXMJhfWQdc80rGs7+hLAGYHYleKJp5oTzr1Ax7pc8/2BYdLigvArJzyuaNXsdZ2w8M4donHFfWThTv/1I8"
        "VLc7Hqq77brdSf8CFfzGXbbGEoAAAAAASUVORK5CYII="
    ),
    ("claude", "any", 27): (
        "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"
    ),
    ("claudecode", "any", 18): (
        "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAABmJLR0QA/wD/AP+gvaeTAAABBUlEQVQ4jd2SMVLCUBCGvz+TwpIiBwgVdB5AZ7T0"
        "BqTkFuQIzztYUGJnSSkzUFBSSWYsUlim8AT5bUgGEBxJp9u8N7v7/W/f7sK/NTWXYjLKkYYX0fZ28PgcAOLWJz3IvrtIR1oAASA6Ed9gVudpVsDm"
        "2B1/S5ReJErbN6d0FOnJkGJfHwi95VkKIPtqd/ZAyQ8VJcI975iWLyYjn4UusFM96iZUS/1a6gPrDvy64ds92ubZa5fxD8PsHg6mpoAdIyqgAm4l"
        "hQPQzoElkGAS9uLaTyzybAqUgrKGcfPaftURTA0pkA7CbNzEjvbIS2pXlisRzY+/Intu6nesTyJ9/LoHf9u+ADiRYT541XcsAAAAAElFTkSuQmCC"
    ),
    ("claudecode", "any", 23): (
        "iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAABmJLR0QA/wD/AP+gvaeTAAABQUlEQVRIie2TPUvDUBSGn5MEwS/cHMVCqTj2lzgm"
        "i6uzg5D8BKH+AqeCi9Cl/8AOLg6VONmUQsXRRaWVQkLudWgSJKQfENupz3Tu4Zz3vtxzD2xYN5IGg6vzw9gMb8sKmvHWRfXm7gPASpORFe0YmrOy"
        "4pEVXaaxUVZsHoXignRFqTrQX9DfF6XqgnSXFlfCuNZo+cBkgfik1mj5ShgvLf5fSODaX38u2k/iGBgn53kGFDAC9gAzyY2SPBZwUNBkzsjnMQrq"
        "UoNYwHeB8zJkzrMlevWcY0PrYVllJVI5vb5/gxUPNNtQUYQIL0CF6ZsPgBOBiYb3fKPAkYZtIACqTD/BUBThzNsC1273PKeTxH7gOc3COs9pBq7t"
        "A/Q8pxO4djtfs55nydD6CWEXQOABReGQRfGM8Jk0PaL1zwp9bliSX0HwYCiPC2BFAAAAAElFTkSuQmCC"
    ),
    ("claudecode", "any", 27): (
        "iVBORw0KGgoAAAANSUhEUgAAABsAAAAbCAYAAACN1PRVAAAABmJLR0QA/wD/AP+gvaeTAAABbElEQVRIie2Tvy8EURSFvzvZKEQQiZ5mrW78BfwD"
        "Opvd6JQ0KDa7lUJlaVZDqRMTOp0KpcZ27CRCoZOIFYnKOwozMjbISsaPyH7VO+/dd87NmzvQocMnWFKE5cKGYDpF8+1sNZiLdSZ5KLNupL60wmTW"
        "ndReWsbt8FnYhcQicNym13FUf/HlMJld51aDmsFpO0kGp7nVoCaz6y+HfQeZsJT3Y+GkgXg8PdETlvK+g0H74HISB4NhKe8jehTtSRpI+lujXNAH"
        "91Pnz0xj6mTMubFYOM9bNphMy1yw7zm39BqWXdutx6JRKd6i9D6hmd0m/X/2Gd90Ig6AO8EscGOwJxgHfMGWB/etBg56DWaAusGRYIqX32UTcfLG"
        "/70OGuXCnczquZWdibBcqAnmndnw6MrOVWvtWaU45EmXBuvZarBwXikemuSPVIP+1trfH31B0+QeovUj0OzSk3uvNtpvRnWY3IOg+V0Nd/jHPANd"
        "QIMMskZEzwAAAABJRU5ErkJggg=="
    ),
    ("codex", "night", 18): (
        "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAABmJLR0QA/wD/AP+gvaeTAAADM0lEQVQ4jW1TTWhcVRg9584knWAweTNvZohgoYEq"
        "tOJGaIgoBH/aRReKSmm1QrALKSQWFYyKIO1CUERKtSAYaBeWUF0ItgjGLloRiRR1ERRltEMRJOF9792ZJNKkmbnHRTo1ibnr75zv3HPOR2zx0jQd"
        "lvg2wIcB5EnMAO6dUqnv663mAYD/J2k8LekcgMkQ8FkuF1pSbj8QXgE4BXBF0h9Aa6pcLv/dwbn1JN77fkmTEl+K42isUom+DSHUAd0F0JGsksGR"
        "OEDma0mSHdqgQpIzy46a+VkzX5PEWk3bzBoTZn7BzE+nabprPSZJsufM/LJZcw8AOEnMsuanEk+Q8AB+JakoapwHdETC4TiO9gJYMPMfmfmnAKBc"
        "Lp4jdRYIEwDgzPyzkvaFwCFJXwEIaypR6u7ODS8vL31j5t8KwV0E9A+AM2b+UpZl94WACwCGAcCRfIHEyWq1/9pm41dXw5M9Pb0/AHiZ1PtxXJwI"
        "YfVeANdD4I8kXwXQ7pg9KGF2q0QlPRTC6t52u2uXxBEzf1nqqsZxdETigwD6AKzUatrmAM6R2HErxACgVxIBgAzHKpXKXLXaO7+8vDRO4u58HqfS"
        "NPu4u5t1qTVCgsVi46gj9TmAsTRN7+zq4iSpa1nWuOwcBkhu6JmEuWKxf0TiYKsVxsvl8iKA0yHgGZdl/aclCHBXbt7UYKlUfLHdxjEJf4XAU0mS"
        "DMzNLVYKhd4P11RSAJZCWOughDqJqtu5kysAeiQ0SX1v5s+Qrfk4jkYkTZP5X/L51iUS323hI0jcD+jPTrNzzuld5/QAgO1k/vc0zd4D+BqJkzdu"
        "LA05py82k8zPNwYljEs42yGakfBEsVicjePoUQCjEnucC/tLpehEoXDHYyHwKgC7NZ8n+XgupxkAF+I4Og8AMGvuMfMrZv759RvTNN1t5qfN/KJZ"
        "9ma9Xi+snZOvm/mfzPzo7YQ7oCTJDpH8BMBvEn4mtR3gIwCmpNbrnUs3y8YAHifDjlKptHDbq/UKkiQZcC5/UOI9krpIHAb4Adm+GILrdk4HJY5K"
        "OFAuR19uMH2rJP77WnOfFN4ANASwReKK5I7Hcd/VzbP/As7Ys+C9gkp/AAAAAElFTkSuQmCC"
    ),
    ("codex", "night", 23): (
        "iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAABmJLR0QA/wD/AP+gvaeTAAAEfklEQVRIiYWVX4hd1RXGf+uce40lGefee+4Zua20"
        "lEr+WNO0xEZoUhFpbZJGfdAo+GBLRSsUbEj0RaQveZFqk4aA0KqIIPahf2ja6tSIhapRER+SQSNxpBUzMc7da5997k1T0vtnLx/mjsxMZ+KC87D3"
        "Puv7vrU2+1vCRcJ7vz3G9H4R2wpcZsa/RfiL2eCXeZ5/fLFcAFlu08zE+/Iw8DPgDMhfIXZANgA7gP+IxDuHw2Q2TWOv0WicEpHB55EBoFo8pBrM"
        "uXDAzC5ZXE25WzVE1WALvuB98Wi73V5zUeWdTqfR78fTwAvNZn33/H632232enE/2D1AAfxGRI6b2WoR2WFmtwMn+/3KDa3WmFsE2u12m6rhkHPB"
        "zakuN49aVPU+7FENQTX0nAsHQgi1/6+2/J5qOO9cObnkQDeohhnVMFANH6mGaGapmaWqYUo1mPfl8851183nOFfc1G4XOxe3LOxRDVYUxTaAZHra"
        "VkH6ZzNWicRtIjwBRBEZzszMXAJsNLNdWVb7YZ5fdqooio2q4WUR+X2SyPOqxd9VdT3AcNh/EujHmOwESOr18BNgbZraXVmWvbncBTeb9Rfn2lY+"
        "HqO8AvZSjP2mCHtBroV0yrlwoFKppMDHYFcAJMAtIO81Go3J5YBH/fx5rzc8ZWbfGFV1Ic/z/2VZ/WC/X1krYk+LcH+M8j7Y5Wb4EXjyFbCTy4Gm"
        "aSoAInIrJNvzvL7NTH4QI7d53znhfXljqzXmsqzx0xi5BvgA5FIROQ9QAesC2UqqAbJs/Lr5R5LntbfN7Lvel0MzeUY1vBVjsm9iYvy4mV3vffkn"
        "sAdmZ8unEzOOAd9xzn0RwIwpYKga9ouMrV6OTEQMYDBIN5lxIkniO96Xt4pI32xwLyCVSrwvMUseB0iS6hNmVm0260diTK4GNlWrw6l5vIXgZjZa"
        "nz+f5/VfAKlZ3DJXWX4WeMMs2ZpMTIx/APKome30vvPPdjt8a2JifLrZrN8swo+Ak953XlHtbAFwrtysWr66lHBJeLA1yUjLGNgFsCuThLe9L377"
        "ySfnJrKsdjTLapvAfgfxBefCayJ2NEn4I2ArY9vXgQ9H4DRAZtOUtWYcMpMfVyqD950L+5xzl4J8AUiTxN7p9yvrs6x+cCXYoih2gKwTkSMjcJkB"
        "Wv1+f5Dn9b1m6UYzeV2Ex5Kk6sG2D4dcn2WN+1qtMee9375cW1Q7345RngHeLYrxZ+fZts35R9izqHG+vNG54qb5tXPddd6Hv41sdmrkP5WRBZ9W"
        "DX3nwr9mZ8uvLWJ1rpxUDf/1vvz+UkUhhJpz4VeqoTfn3WGvmVVHareMyM6oFo8sdMzPSjt79lxerQ7+AVxlZn8QkUkzuyDCN83kbhHqIvZUr1d9"
        "eKFfq4YjwA2Viny5VquFle6Cdru9RrV4RDX4JZMmel/esfDf6WlbpRoOjybWvuXwVpqhqeq5K9N0sMosbZnF54AxYBLsPRFqZrIL+JIZB5vN2r75"
        "V/u54EvDOdeCyoMi3Ax8FegAx0B+3WzWXl4p71M1qsL9jouVLAAAAABJRU5ErkJggg=="
    ),
    ("codex", "night", 27): (
        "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"
    ),
    ("codex", "paper", 18): (
        "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAABmJLR0QA/wD/AP+gvaeTAAAC+klEQVQ4jW2UTWhdVRSFv33z7us761xqfIKhRQXT"
        "gVJ/JmJLxEHAnwiCiopQf6DoQAqJRYRWiiNnioNaLRQsRBwIIuJPi9iYQVtEKv4MjA5ssaE4STUOTHrvfUle7nbgffXxeGt4WGvtvfY+58AQhBAm"
        "JH0lKZe0FmM8E2OcGsbtYWSIyRNm9gUwX1XVIWAWaAFvp2m6I03Th5rN5q1pml7a2NhY7emSfpPR0dFRMzsOvFQUxXSn0zlrZovA9po7BiTu/hRw"
        "IYSwZ7CRRNI+SQuSLgAGbIkxHgwhrEiay7JsZ78gxviMpE4IYVfvzGKMH0r6K8Z4VtLnAJI+izGel/RIHfkGSe+GEB7vCSUdk/QJQBJjfNrdp6qq"
        "2g18CVQ177okSSaKovha0mtmdtLdczObDSHMZ1l2O3ACmABIqqp6Hjjc6XQuDubd3Nx8TNJ3wMtm9lZZlgfN7BYzu1RV1Y/u/gqwCZCY2TiwMGhS"
        "z+leM3vQzHa6+2SM8TQwVhTFC8A9ZnYNsAZsSYAld7+5FldAVpvQarX253m+lOf55aIoZtz9RuCIpGONRmNR0iRgIYR9ibt/bGbT7XZ768jIyHHg"
        "Yl15m7vbQJdLeZ5PAuPdbndmeXl51d2PmtmTSVmWRwHvdDpnut3ueFEULwL7zeyPtbW1I5K2ZVl2vaR3ajMHrvD/HVwExpI6YzCzf4BvJc26++U8"
        "zyfNbA74taqqeTP7ZsgcMbM7gd97riPu/oaZ3eXuN7n7byGEN939AHC4KIrdzWbz00GTVqs1Dsy4+/s9o3PAo3meL5RleR+w18yCuz9cFMXrku5f"
        "X1//Hliu+Q3ggSRJzgEnyrL8CIAQwq76lT/XXzHLstskzUlalXSI/x5vImlR0k8xxr29DV9FCGGPpCuSfpD0nqRTkjZCCB9I2t7Hm5b0d7vd3tqv"
        "v/qNdLvdX9I0nXV3N7Nr683cYWan3P3PVqu1o9FovGpmB4BnV1ZWfh42/KGIMU7FGE9LKut4JyXdPYz7L6rVF8IHYGm9AAAAAElFTkSuQmCC"
    ),
    ("codex", "paper", 23): (
        "iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAABmJLR0QA/wD/AP+gvaeTAAAD50lEQVRIiY2VX4hVVRTGf3tfZ4772+fIHZkKK+rB"
        "yT9FWVgW4ZOVqWU9mAU9VBT9gaBE36KehDKkMRGCguitXurBTKeMssyioIccRNFEIrOwQYeBe8+do3PP6qFz43rxDm3YD2ets7/1rfWtvTbMsmKM"
        "ayTtkzQlySSdijG+Lenq2c51lutnl7QLeBE4A+wxsynn3FJgLdBwzj1uZme99xcajcZxYOb/BETSK5IsxjgKDHb7QggbJZVVJp09GULYDqSzMp83"
        "b978mZmZ08C+PM83duxZlg232+2twLPAeeBdM/vFex+BtWb2KHDUe7+q0WhMXAKaZdlwjHGnpImKzfLKNRBC2CRpUtKFGONovV6v95KKMd4rqSlp"
        "7BJHmqZLJf0haUbS75JKoAbUJI1XwfZmWba4q3TrJa3rKdkmSRZCWNmxJTHG45ImQgh3SXpNUkecUAE/0MXw5hDCV5KmK9/nWZYt6fCUdEHS6wBe"
        "0tNmtgh4otVq/dibLkCe519kWTYs6R0zO+i9/zLP82Ez2wzc2W63x2OMo0NDQzXgTzO7FsADDwPH8jwfuxxwxfbldrt9HLgFKMuynAaKVqu1w3u/"
        "CPjAzF4qiuIEcJX3/hyAN7PrgaN9cB2AmW0A1uR5vhK43zn3iKTDMcbVjUZjIs/z551ztwMngblm1uwI81MI4UCXUN01lyQD5vQGrXr9L0m7kyQZ"
        "qewDkvZImk6SZKF3zn3vnLu760qPA21JW9M0jX0yMgDv/TLgcK1WOxJC2ABcBJ4DnPf+BZIkGZFUSNoLDAAkSXKDpE8rZtax9zIHYpXexRDCm10a"
        "fSPpB18UxUlgO7BO0reSbiuK4tc8zx9yzj0JHJV0MISwogJaLuk7+s8lzOwckHoA51wGTAMjwM+S3kvT9Mpms7k/z/NlZvaRc26fpEPAfjP7pFOa"
        "PuA3Ab95gLIs5wNnBwcHFznndgJPlWV5Isa4BZjrvQ/8e2OPeO+XtFqtHf2AJa11zi0GdgMQQnhDUkE11bIsW1zNcZNUhBAOxBiXddV0TaXFJTWX"
        "dIekvyUdAZIO+MpqJmzqZhFjXC1pfee7CvpZFXS8ymZO1ZanJV2UdCpJkoW96YxJymOM9/WmWq/X6zHGt6q5MRlC2EzVQSGEFVWwMyGEbd0T8z/F"
        "0zS9oizLr4EbnXMfA2PVNb/VOfcMMAS8771/tXteS9oNrBoYGLhuampqsp8WAGkIYZukcz0vTRlCeKzn30TSrurF2nI5sH69WsuybKQsywRYYGYf"
        "AhkwZmbHnHN14EHgGufcjmazuYVZWnPWJWlBjHFU0klJbUnnJe2JMd4z27l/ABCXWmidtVjWAAAAAElFTkSuQmCC"
    ),
    ("codex", "paper", 27): (
        "iVBORw0KGgoAAAANSUhEUgAAABsAAAAbCAYAAACN1PRVAAAABmJLR0QA/wD/AP+gvaeTAAAFDUlEQVRIiZWWX4xdVRXGf+vcO713f/vezkzB0gcN"
        "L9IMxPinEY0oFYMgEYpoSKo8iInWkMhDUduEmkglxsQY8b8gNCEoKjyQ2GLV0oApITFCCRDQlkkwCEb+Vcqk9+wz7emc5cPdV2/H6Qyul5NzvrO/"
        "b33rrLPXNlaIycnJ6bqurwc+BZwLtM3sOWBv0zTfr6rqhZU4RmHLgb1e7yNN09wDrAVOAIeBBeAcoAckM7uuLMtfvFnBJSOE8AFJlaQTknZOTU1N"
        "jcEdSVskvSGpkfSkpOclPS1pVwjhg/+P1kSMcVbSgqRNi8HVq1evkfQjSbUklzQv6W+SBvneQwh3A3oTpsKX86LbF2FtSV+S9C9JHmN8NoRwNbAq"
        "460Y40clHczr9wPtpUTaknZIOjqW3ftGYCZ5JmNvxBi/MiayODqSfpsT2r4Y7Eral4nmJL0qyRk2ATHGGzO2IOn2Xq+3drSw1+utlbSj3+/PjBPm"
        "Ur8u6bVTkpJ0W3byUIzxrFFWQDfX9ZfZ1XvG+FbFGL+am8QlnYgx3jI9PT05xvsTSd7tdjcCFDHGdwJb3P1wVVWbyrJ8ZbHtoigMOJBSeiKTXBFj"
        "fNrdtwHb3P3TwEvufsPx48dnJX0BKIAn8/q3kx9cm69fA8rTfINRyc6V9Afgfnd/q7tflVK6o6qqe1NKM8BNufR3SHoUeC+AmZ0ciZ0PeFVV+5YT"
        "Aq5smuYp4KSZXQo8aGYPxxh/MDk5OQ1UKaWb3X3GzH4NbAC+CODuhwAKd58EqpVcAbWZbUopXVGW5f6U0pVmdrm7X17X9ayk64BWVVUvlmV5jbtv"
        "BJ7PYu8fOXsZUIzxrGWEDNhbluUp7suyfMDM7geOAd+S9Hiv17sIoKqqR5qmuQg4YmbfjjGuK4ADAE3TbB7jOQgg6Xv9fv/MMcGlMzF7tNVqrQf+"
        "1DTNHyV9E2B+fv7v7n4zw53kcwVwJ8MN9evdbvdsgJTSzqIoLgYuWFhYmB2VYbk4duzYkZTS1iy+cfS81WrdC+DuFxYppZeA7cAZRVEcCCF8CGAw"
        "GDyUUtoA7AD6wMdjjJeNC8QYL3H3/9k7x2MwGLzKsCfWFln1YMbOzh32qxDC24CFlNJtExMT681sj7vvkbQ3xniJpN3u/jtgYgXTPaDj7nMFQFEU"
        "52VgF/CEu3/GzA5LugnQ3Nzc0bIst7r7hcCH3f0BIBRF8W4zu285pRDCZQwb8bGRsyJjf04pnQ9sYdhhOyUdCiFslvR5M9ttZv8EPpFSunQwGPxl"
        "BVcys28ATavV+vnI2XMZ3AA0KaVd3W53vbt/B1hnZvcAt5jZd8uyfEdKaQ9AjPFd7n7xUir9fv9MSbuB84CfDgaDQyNslaTXJB3t9/tnjC/qdDrn"
        "xBi3jf+HvV7vLZJ+Julk3oR3AKxZs2Z1vj8ymnlZ8NRRFGPcnsHfA53TlGUihHDDaOaFEA6Nd2gI4YLRLJT0SghhK9BaiqgtaX9+8fEY48f475QN"
        "IYTNIYTDGX89E53SiZLuzElcvxhbKiTprrHsKkkv5EOP57LdOrar/CdCCJ/Mw/WvnOYosNhiXdf1b9rt9j4zaxiWcwJ4EVgHDIC7yrJ8jOGRjqmp"
        "qamiKG40sx8Cx4Gr6rr+x1Jiy54bxyPG+Fl3v5XhPlcCz+ZEZvL15aZpNs/Pzz98Oo4lP95SUdf1U+12++6iKNzd15nZDDANPGNmP+50OtcOBoPZ"
        "5Tj+DebP65bC0dZuAAAAAElFTkSuQmCC"
    ),
    ("cursor", "night", 18): (
        "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAABmJLR0QA/wD/AP+gvaeTAAABtUlEQVQ4jaWUMWgUQRSG/zeboAmKe9lLDkEDIohY"
        "ipWNEVIFAiGEVFpYWUmstFIjYiNCwDQiVmmtJLZWqZMcaS8INhcub2Zno4JyevvbXGRvud0s+Hfvn3++mTcPBiiRqp9R9U3n/K6qnynLyjDTOXeR"
        "NC8B3MllPvV6stJohF9KQe12e3x0dOyRCB8Dcrrg8C6AtyLpkyiKvg2ASEocHy2RfA1guqyFjA5IWa3Xz70XkVQAwFr/EcB4RUBe3+v12uJIv7gB"
        "oJWmeDg1VWtWJcRxPJ2m8hkATMa/ZQy2rfUbnc6PRhVQr4dXAMbyoOP6bhD83lf1q60WTxVBnHM3RWQ5u3GYzojgWa2W7B0exnP5RZKGNOvITL0I"
        "dKwrxshm3ozjo3sArudbOUkDGVU9S/JFaaiKjAmeAjj/X6BOJ7lMyoOhBwCACHargIKAawDyk9z5B5qYCOf7o/xaBLE2mQUwn7HapNyPonAhcyNh"
        "FIUfut2f10g8B/grCyE5AnCtX3YBvCH/XJ2cDN+JSFrYgnPugrV+w1qfWuvpnF+x1tNav5kkyaUqzzAgVX9b1TdV/dZJH9tfcnS4jcj/bDsAAAAA"
        "SUVORK5CYII="
    ),
    ("cursor", "night", 23): (
        "iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAABmJLR0QA/wD/AP+gvaeTAAACLUlEQVRIia3Vy2sTURTH8e+5jdpokWaS0Liw4MJC"
        "N4KPrYLosohgl3XXjVisRURc+Ai4tBqr0j+gO11a0ZUPcOdaUKSrQluSO7kzlYKPzBwXNqHESZqx/nb3nHs+M7OYe6GHhGHoWevmrHUb1rq5MAy9"
        "XuakW1NVje8HE8B9oLil5UQoe97gUxFppMZrNXcaqIhwpMvjvxjDjOd5r3rC6/X6cBzLPeBiZ/SvLEaRXB0aGlxKxNfW1vb19e25LqI3QPpTwM38"
        "AuZF4lv5fH69hVsbnAFdAA78A9qeVZCJQmHwTWazcAFYAXM+k9GvO5GjSKdUGQdaOMBxiD80Gswbo7c9zwvTwsvLy9lsdmASeAlg2vq7gCtxLEu+"
        "76ZVtS8N3t8/cBMYbq7b8WbyqlR8P/hYrbpTvcC+7x8U4drWWie8maPG8N5a9yIIgkPdNqqaWWBvGryZsUZDP9Vq7lxSs1qtnwTG2+u94gBZ4Fh7"
        "UVWNMfKAhB8yDZ4Ya8NJ4ERSb0e47/v7RSh36u8Ij2NzB7T03/FabX1EhKluewyAqj4HVtPgItEssDuhtaKqz1p4sZh722j8OKxKGfT7drC1wVlg"
        "rK38E5gTiUeLxdy7Fg5QKpU2isXcXREdARY6waqaAa20lRejSEYLhdx087iFlDeRKmVjCFR5uDn+WSSayefzr7f52OS3tLZ+2VpnrXVqrXtirav/"
        "WdcvpT3YErN5+z+21n2z1j0KgiDXy9xvhh/wE4RLBKYAAAAASUVORK5CYII="
    ),
    ("cursor", "night", 27): (
        "iVBORw0KGgoAAAANSUhEUgAAABsAAAAbCAYAAACN1PRVAAAABmJLR0QA/wD/AP+gvaeTAAACqUlEQVRIibWWTYiNURjHf8+599KUxp37zstGycfY"
        "IAkrsUApUTYWSmGHBVc2NEUU+UiGFDtloWTJitlgaYHyUWTrNnPPueedQejeOY+FueMa78z9mPFbPs//nN97envf80AblEpfYucqt62tfHeucrtU"
        "+hK3s15aCalqztqRg6DnRehtaCUgF72fP9DXJz9nLLM22QY6AKycJvZRRPqjKP+gI1m5PLpCZOwqsLPZAzUwaIweLxQKb1qSee/zY2N6EqQIzG1D"
        "VKcqondyuWx/d3e3TZWpqnEu2QdcARZ0IJlMRYRzhUL+poiMTcicc4tCMI9EWDMLkr9Q5TXUdsRx/Dn7u5TZKKIrVPVwCObxbMqyWX0CuU3A/SxA"
        "CEFEpEtEbmUyOigSjkVR9G6mImuTLaosVQ0CYFIy21TNK2v99UqlMr9Tkapmxj+ZCdJkADngaAjyyTl/7PfC9nAuOQKsbkVWJ1JlwLnkxfCw39yq"
        "KEmSHuDM5HozWZ21xvDUWv8wSZIlzcK1mp4Dok5ldXbWavq2XK7smirgnFsJHErrtSsD6AJZN1VTVa4C2bRearFTrPW7ge1T9Ts5WSqqOge4PF1m"
        "1mTOjRwH+v67bGjo60LQU81yBsAYozORZTLVC8CUf5v6/gYghOpz4GUnonI5WQccmCbyMoTqswlZHMefoyi/HtgPDLUqUlUxRq+R/jqcCMUoym+I"
        "47hEY0hEQm9vz90QqstVOQs0HWCs9XtV2TSpXAVuGKPLoqjnev3ihGlmkOHhkT5jwnlgz78n4uyPH18vdXXNew8sbmgNioRiFEVv0/ZsZbraOn5V"
        "rGqUASLC6fHSB1U9EceFR832a4qq5pzzRWu9t9arc8k9a/03a713zhdVNTdjyWT+TMT+m7XJrdHR0d7mq/7wC/FQLISLGdq6AAAAAElFTkSuQmCC"
    ),
    ("cursor", "paper", 18): (
        "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAABmJLR0QA/wD/AP+gvaeTAAABcklEQVQ4jaWUP0sDQRDF3yTCZd6sXUAEFVSwFksb"
        "FawEQUTsLKysxE4rNWAngoiNhZXfQPwCgrV/0FIbC7VLoWRFC9fmIpfzcjnxwRY78/a3ww47QI6cc5Mkb0heO+cm87yZUtV+VT0h+UUyJNZZpVIZ"
        "yjojqT1JrgPYAFBpc8+niBxFUbRZr9df0yBR1QUR2QMwULDwFwA17/0xgC+JyzgFwIKAtN689/OIQU9mdm5mo38hqOoAyXsAKDWDIYSJEMKlqp6Y"
        "WU8RUKlU2gWgLaBmTkSWQggPJGsAopxqxkMIiz8H2/gcgG0zuyU5k1WMiBwi0fV2IABACGEEwFk6TnIZwFgLOQ+U5alWq90AdnJNRdRoNLYA9P4L"
        "FEXRsIisZuWaoOsioHK5vI/fnbz6AXnvZ+NWPraDmNk0gNlE6BnAivd+LstPkjWS78lfD6CL5F28/zCzg/jR86WqfckxoqpriTEy2BGQlnNuKh5s"
        "F50G2zdxl10fe6CXcAAAAABJRU5ErkJggg=="
    ),
    ("cursor", "paper", 23): (
        "iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAABmJLR0QA/wD/AP+gvaeTAAACOElEQVRIia2Uv2sUQRTHv/P29nbmzbHHnU0sDFgY"
        "CIKg2Cr4oxGiCKbUVDbiYRQRsRAVbCwiF5X4B9ipnQG7qKXYCYIiEURIQOQK3du9zZF9Ft4dYd0993J+YIt535nPzC6zz0EBfN+vO45zz3Xd567r"
        "Thhj3sZxHBVZOwyy1s4x83dmli1PyxgzD6A0bLHKCyqVypEkSZoA9uXNEZFPSqkrYRi+LCQ3xkwCuKuUOjfsVCmWNzc3L8dxvJont8x8DcB1AHoE"
        "cZ+uUuqx53k3W63Wz4HcWntMRJ4A2LkNaZp1IjobBMFKCQBE5AyANRE5XS6XP49j7na7jSRJZgGsAACYeal3CzastYu1Wq26Tbdh5q/MvAQAlApd"
        "EbkUx/Fq76o5o5iZ+QaAyf44Le+zQynVZOZ3WuvDhY5szC4AV7fW8uR99hPRG2Z+obXePWwiES0A4FHkfWaI6AMzn8oKtdaHRGT2rw0LygHAADiQ"
        "USciuo+MH3IUeSbMfB7AwaxsLHm9XvcB3MnLx5LHcXwLwMR/l3ueNyUijWFzCACI6BmA9VHkjuMsAChnRGtE9HQgD4LgVRiGe/Dn+3X+JbbWHgcw"
        "kypvKKUeaK2ngyB4PZD3aIdheFtEpnodMo+SiDRTteUkSabb7fZ8v92m5QCAKIq+RVE0R0RHAbxP58aYBoC9ACAiH5VSJ8IwPNnpdL4Me9vMUzLz"
        "RWb+0euaj5i51RtfwIiNLRPf9+vM/JCZf1lrF6vVaq3Iut/V96xMSmqkOgAAAABJRU5ErkJggg=="
    ),
    ("cursor", "paper", 27): (
        "iVBORw0KGgoAAAANSUhEUgAAABsAAAAbCAYAAACN1PRVAAAABmJLR0QA/wD/AP+gvaeTAAACo0lEQVRIibWWPWgUQRTH/2/2zr15s+HuiMFGEL/S"
        "hCDhtBItJBKQBKwEC9FCRC3MpTKSwo/CQggmNkknWAhip1aaRi0VomAsDLYRUTkku3Msl5ux8Dasl/vYu4t/WFjm/d/7vd0ZZgboQJ7nDTDzIjOX"
        "mXnR87yBTvKTKs3Ml5j5BzPb2FNSSl0H4CYpQu0MSqlRa+0cgKGmRYhWjTEz5XL5aVcw13UHHceZBTDerqGYloQQU77vf0oEy+VyuTAMp4moiIS/"
        "p04VAA8dx5lZX1//GQ84sXehlDpXrVafEdEYgFQXoKhmwVp7MZVKhRsbG+8BWKD2ZVLK3UT0AsChLgGt9BHAKa31WtT9UQCDAK4YY15uJ0kI8cpa"
        "ewzAkwhGACSABSHEkhBi0vf9z72CPM87YYzZV6sP0cAzaoz5oJSaz+fz2R5YjjFmLj7QCAYAaWvttTAMv0opJ/HvQkokKeVVAMNJYJH6iWiOmd9l"
        "MpnjSUHZbDZPRDfrx9vBIo0IIV4z8/NMJrO3nblSqdwB0N8tLNK4EGKFmSeaGTzPGwJwuVGsUxjwd9UWmgWNMbNosiF0A2sqZj4NYKxZfDthO4jo"
        "XivDtsGUUlPW2oP/HaaU2mWtvdHOF8FsLzBr7V0ArXYbuwkjorcAlrsBMXMBwIUWlmUierMJ01qvaa0PE9F5AN87YBER3Ufj6fhlrS1qrY9orb+h"
        "zmSCIHiktT4A4DaAsB1JKXW2dnzEVSGiB67r7i+Xy/MAqlGgUUe+1vpWtVodJqJWFxhZm6u4loQQI0EQTJZKpd/1CU1XYxiGq0EQnCGiUQBbLjDM"
        "PA1gDwAQ0RcAE1rrk77vr7RoMJHSUsoiM5eY2SqlHjNzwMwlKWURQLpXwBbFbsQBMy/09fXt7CT/DxCC0Zn67nq8AAAAAElFTkSuQmCC"
    ),
    ("vscode", "any", 18): (
        "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAABmJLR0QA/wD/AP+gvaeTAAABuUlEQVQ4jaWUvUtbYRSHn3ODtwU/OtjVgkJAhQqW"
        "a5UWh+KgKHSq4F/QQRBFOpikghWM4mKLSkE3cRA/FjGtaStuinKtuIg0oINOOilVSExzOkTx5sZ8lJ7p5fx+7/N+nfcI/xLv9goxr2eBp4hMUKBT"
        "DFhXAJI3xLdVinhWgAZH9gwYw4xP5gcKbJehxipQncHxKzfo/U4VCV0FnmSzCQPrD4kWD6GEGbG+pag+ux4hBJS65imuazGIFocQejH4it8epH3e"
        "A0DfTgvCWjpEllDG3DsyXON+vOVhAnYnhi4DhQ49BvQQfNaOyEU66PejVmDRsWITyiRQ4PAdI4lXBK1PIOqGJEHj3iiRww7QqfsMQAj9U8vQ840M"
        "etrR/isMuiIP8FbMgbzN4GlDPLsEtl9kBxWdfwHe3KV0DaWT5OXeRhlqrOO3u0HvrT3n0RIIg0SOmhm2PoO8Bi4dugl8xP9zAdUSNyhZkNclH9DE"
        "D4J131PUZEGuAI9d89IKMvcX8dmVCGFyfJHcrzZsHRCPvwT2s7gO8nv+0YYTzFgj6GZKXjkF/Jjx+vz7Edw0ttgMSA0wgcn0bWP7C5YofavmZ0TH"
        "AAAAAElFTkSuQmCC"
    ),
    ("vscode", "any", 23): (
        "iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAABmJLR0QA/wD/AP+gvaeTAAACNklEQVRIiaWVTWgTYRCGn9nY2PgDvQiePKpFFExX"
        "tIKKxZOIeqqCpb0o5OZPQdik1mjpRqX+geChemhtVSgIitSD4EGKOWQT0FK0ePBQBEEKFbTBlOx4SJvGkE036dx25n2fb5bvY0ZYTfSk23D1MTAD"
        "3MRuGQfRpbLUDbackwjPgMZiTplEdICv30YZa8/XB485EZQHQMBD8Rm0u3a45fQiXPOh/FUDXAUrPYBwya+jAO9JN6OE6Q8/Lb2QYsSnguSyT4B2"
        "/82AEMscRN2XQBPCOG6+k8Te2aLi8sRGAqEXiB7xIHxECQLN5SUDdV8BTQAoR5FAhlh6HwBWZhNr1r7zBMMj5nOtwI9KRQPhYVluC6rvCxfnToCY"
        "FXx/QLuwzXPc3Z/1OBiDftMCLgBuSb5h8UVsreCZJkAr9p5hL+gyHMA274N0AQtV1coowZBJnzm5EngZDmC3jAB3PJXCaxJmB/Edv/2A/4dH0x1Q"
        "5Q0rx7CcEeJTG2qDR53zoENAQ1W1cIZc1uGKs9MfPOrcAO5R+hewgHIVmK7g2UaeJNFUp5/OI2W5GdQ4RMK8jhoHQFIVfOtBhog6g1z8EPKGi3Ec"
        "mCt8yhs0v5tEOAlAIvyTYGMb8NbDf5Z1wSSwuVKxMFssZzsiu7DDY56z5e/8MCKnvLr0hvuK2qeisbKk2IeSMLuBXp+GuRrgi2GbfahGgHwV1ReQ"
        "0/Xv0FjqBCrPKd2h8An09up26FJEncPAIOh3kFvl2/8ftP+xyBLh7WEAAAAASUVORK5CYII="
    ),
    ("vscode", "any", 27): (
        "iVBORw0KGgoAAAANSUhEUgAAABsAAAAbCAYAAACN1PRVAAAABmJLR0QA/wD/AP+gvaeTAAACo0lEQVRIia2WTUgUYRjHf8+0u2GZZRAGRoEhBnYx"
        "Rwv6gCIJog4dlA6JBNFNgihzdwsGatevULBzh8AOKR5CKU1CqIhFx7QPL0p+HIKiQx9K0qjzdrBs1Z1xZ9n/cd7///m978z7PvMK6VLQrEKIAGMg"
        "DUSLe1dbJC2gkHkFaFlRT3iLUs2MTz6ko2IxDTAlBIfuIlx1MX0A6hifeJQ67LLpZ4fcR6nK5ALSmRrMMDcxTweK0x5StndY7btsNKsLOOw16gPA"
        "iGVh+S6i0c0d/aOjuya2C7F6gELPkwSEUCwH8T1FUQT8RLhERO9Y4wya+xB6gd0u9aYAG8hLNKihfM//ggCyULQTMlsxRgPLrvBgKcJLd5DqImAV"
        "A9NODh+CSvC8GmvuIOE3FSzaBSg6gUyHGgsoFaZObwJRhEzH6fhg4WTca4xXKcoeRmMzEEgUBj4hnCda8sqRECeN6KEv+DOOAX0JxrNdQP3M2zoR"
        "PSnQEgzAKJxlZutZYO3GWCsFNDA+UUZT6edkQf9hAPfyfxPIuAA4b30A4TZRvfZfv0sNVj2+EWuuDdjrmlDcImTWU96+ITWYMZrJlh9dQHkSGQFu"
        "kJ/Xx/WBnd5goVgO83MvgLIE498AyyF7HL9mEjaPJA9beajjNYBoRaDOALMO+VwU/QQHa0Ct22e1hIda0Uog4yiRA9NES/qw7RPAV4caPkQaCJmP"
        "MV5vd4Ml3xtvDhZgSy+wx6XeFC69cWnpS12/Co0nrl0/PJKLWugB9rutwEne/2fG8DasxS4g6Y3xT9r6ltWwou8EOIXQ7TG56B0GYOi/8M+cQ3jg"
        "IZXiHWRZSggONSJcc7bwHk3VMTbZns57YzMrP8sIqBYCehuG2JCuSypAcLASkQioMWxppF5/ttryB4JD2pqSjUvnAAAAAElFTkSuQmCC"
    ),
    ("copilot", "night", 18): (
        "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAABmJLR0QA/wD/AP+gvaeTAAACTklEQVQ4ja2TPWhUURCFv7l5iRE12ew+XS3iTxER"
        "QRCMETtRsVALLcTGwkJEkkawsA4BC7GxiCIiNtaJipWohSIIgiCYYITYBAnuvrdv86dkk73HYn+ymg0IOtWdOecezszcC/8pbC0gSZId3nPUe3YB"
        "MuOrmX+VyWSm/koojuNuyd0GzjTBPTAC5athGH5rBFxjks8XrkjuE3DQjDfAlxVUE2a8BQ5Dy1g+X7zctJUomumLomQuiorH61cli6LkZRQlLyXV"
        "3cVx8UQUJfP5fLF3lSPJnwKehGHqRb1vMwHjwHj1DEAmk3puZk+d08laLWgwtQkoNDG7vTqb30JSLNG5Ssg5dntvLY3k6em5zbB8FNDs7Gymo6Mj"
        "bpDqMbNS3b2kII5nBkHXgR/AKOidma2TuARMUtneTjMeSCqBHQLOAhskboRhatDiOLklca1it2WPWXkAtNvMloEX6XTqDkChUBwAjklqBZuQWobN"
        "yp+r7m5aFCWLQBtAGHbVN5PL5bYGQRCm0+lPFaHCvqWltlw2u/F7jRNFSW0BJVcT+TPMWoe8t5Fa7r2NBEFpqBkXaHPVuTQRIgBaG0qBZK3NuMCC"
        "k3QeWABIkiTVAD4G3VtJdV9itJYVi8Wu6nHeOZ0zgFxupsc5fxfolXgI9igMOz80PkIASS6OZw+AvwBcBL0rl11/Npua/O1T5vPJETP6gdMSC2Z8"
        "BKaprH8bsB9ol/RMsuEtW7pe10fRrOGpqan17e0b+8y0V7Ksc0hSznsbW1ycf9/d3f1zjVn9e/wCtagDwrBlaHcAAAAASUVORK5CYII="
    ),
    ("copilot", "night", 23): (
        "iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAABmJLR0QA/wD/AP+gvaeTAAADHklEQVRIibWVTYgcVRDHf/VmHNiPkOme2d49iAYl"
        "BFfFiwgeoibBiCLEg6texcMGEeLZk4goePAQ8CBIvOQQ4lESRHQxaBSEBEISDwFF3LBZ571+b6azOTg90+VhPpwdZz9EUpduXtX/R9WfftVwF0N2"
        "W2it3aOqM8BGkiQb/xuepq3niqL7uogcBuZGUn+KyIoqp+r16jf/CZ6m6b2q5hTw7M796dci+katVrs5njH/Boe3Vc2NPvgWcAkYF94ELoOsgxxV"
        "NTfSNJzYtgfnwjHnglobPvPe3zfsTVWca37iXFDnwklVHU4cQtjnXPi8p/Mvbgm3tnneuXBpVPxPLhxyLmijEZ4az6mqWBuuOBe+HD3fZIsxegD4"
        "UUR0HCAipV6NlCfkVEQuAg9tCVfFAN3Jc+li71kc2CLfAUoT4VmW1YAEeHCSVISX+2+vTESr7AeSVqsVb4I3Go3ZPO98AEwDz1vrjzebzQhgff12"
        "Ym34WJWDInIeeCZN/UdZltUBms1m5Jx/U0SPAtOdTvfDRqMxCyBZltXb7e4FYFGE31S5DIMuh9FV5f25uehda8N7IrwzboGqnjVGHlflAeB6pVJ6"
        "Wqz1Z0Tk1X7N9Xo9esR7/6iqeUKVugjOGP02iqLfB6AQwr6ikCO9vFoR/TmO42vOhWvAwz0b5UxZRJbG/Yvj+CpwtWdZa7+qzAFDeLdrkm5Xv5uf"
        "r/46yf/+JEuGCbd0NESKL6D4YXV1dQpgbW1tGoqLpZKe3U4HlLYF9+BMA5WZmZkKwNTUVAUoA7M7aQ1wYQd8B9B2u90ByPO8AyiQ78BeMcboMVX5"
        "qn8Qje4UgKIolkVkaWFh4Q5AkiQbIvKaMbo8WtfXRf1pz6l2XgIGi8m/5VwIzoW/nAunrQ2HVHXT5zYeqlpyrnnYuXC6r0ut9ccHu2nTgmq1WnG7"
        "XZwQYRmYB1Lge1WuGMMfILdB9xQF94vwGHAQiIFbInxaKsnJarUahoZu0dE93vsjquYF4Elgkd7tHcQd4BfgJxE5F8d7V0SkM87Z9T/Ue7+3XC6X"
        "8zzPa7VatlvdXYu/AQ7IjJU/gleTAAAAAElFTkSuQmCC"
    ),
    ("copilot", "night", 27): (
        "iVBORw0KGgoAAAANSUhEUgAAABsAAAAbCAYAAACN1PRVAAAABmJLR0QA/wD/AP+gvaeTAAADp0lEQVRIid2WTWhcVRTHf+fOyxfYZL4hUZrqQqkI"
        "lZZa1FIQpBIUF1LJQouIRUStILbdFCpF/MAQBBWyEsG0C+2ikEgjLlyIUApacOPHQlHRNPru+5gEmmQm7x4X85LMjDOZSHf9w3DnnvO/5/+/d867"
        "b+BmhWyH5Pv+CGQeF5H7QG8FyYGGqvInyBXV6my5XF64IbEoinY5J2+r6pNAZgvqGvBpJsPpXC73+/8SU9WeIIiOgbwL3NLNcQOWVPVUsZj7SERq"
        "XcWuXVsq9fSsfQHsBWrA98BvwArofpC7Gpb/BPot0AfsAu4FeoDvajVvbHh4h7+lNWujGWsj9f1oslKp5Ft2bHw/vmRtpNZGs6pqGvNxHOd8P5pM"
        "8xe3FAqC4DZrI2dtNNOZEz9nbaRBED3bmRN9bm3k6o21iSZnzskeQFT1UqdCqlpNx//8Jg2cOUAymcyejmLAjnSMOxUCRtNxZ2cxovpoBjuKGWNc"
        "+q2J1FLqIICIeXALQ+vrk45iqnqkXqhesBVhGN4D8nDKPRwEwd3teMaYQwDOuSONcUkXekEQvwhMAL2AA3nHOb3Q12f+WF1d7c1keg+p6iQwDDIB"
        "ehKYF5ETSVL9ur+/v7aykuw0RsdBTqYbqYK+VijkpkQkEVXtCcP4oiqPpgbOgewD3d3G9HXghWIxN21t9AwwBQy04f0AXAWeTuezhUL2CfH96KwI"
        "ZzaPkrPFYvZNa+MxEblfxOVVjRPRn51b+6xUKs2vc33fHzHGG1eVO0WcUTWhql4uFrNz1sanRXh94wiFM54Ir7baSq+amfTTEanwe+1yvh81zVU5"
        "Ydhs946wtrLf2mje2uiN5nj8lrXRX74f7+tWAxhsfc7aQsQ9AAyL8FhzXMeAEWPad28rDKDb0bvBPIAa4JNuLOd0BUBVlptWq6zU83J9G2Ife4VC"
        "9lgYRquq8jyACKOq6onI2jorSarTntebd465ZjFeEtFHkmT1fHNcvSCIRzcjMlUoDL2ysf0giMdV9X2gDPwiwgeeZ6aHhobCbbgGYHFxsVCrJUeB"
        "46rcAfwtIscLhewFaDnrMAyHnDOnQF+mfr9VVeUrY/RLcFcymcyP2Wx2o6crlUo+SZLdqnJAVQ+DPET9BqqAfGiMm8jn85WN/bVzGATBoKocBfMU"
        "6AGa79Bl6m/tAZD+hrhT5bKInldNzpVKpaXWul27aGFhqex5awdB9gK3g5ZVGRBhGeQf0F+Bq7Wa903XvwE3Lf4FOJG7ZMaLoPgAAAAASUVORK5C"
        "YII="
    ),
    ("copilot", "paper", 18): (
        "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAABmJLR0QA/wD/AP+gvaeTAAACMUlEQVQ4ja2UP2sUURTFf3cmm913Z5ddSUQt/Ick"
        "iKAIamwlioVaaCF+AQsxjWJhHQIWIkiKCCJ+hY2KjZJYWAliEdCQFNqIiIEEZXdmNokz18KZMCa7IOit5txz7uG8+3gD/6mkF1GpVPb6vj9qZvsB"
        "E5FPaZq+iuP4818ZOed2i8gkcLELnwJNM7sRx/GXIuEXgapeE5FpYFBE5kRkFRgAMLNFz/MWgCMicrNUKq2sr6+/2xLNOTeiqq0gCM4UEzvnZp1z"
        "s8V0QRCcVdW2qh7Pe97GhMh5M3sahuFMwchEZF5E5gHLm2EYvhSRZ8C5vNdXMKoBK1uiwp5sN3+UmS2LSH2LkZkNs2ln1Wp1e5qmo2ZmtVptoNVq"
        "LRfoITNb2wgC9KnqOHDbzKJs2W/MrCwiV4GPmW6fmT0WkTXgJHAJCIA7URSNi3PunojcAvB9/2CSJGPAMPDTzGbiOH4A4JwbE5HTQAlY9H1/KkmS"
        "hew0d0VVV4F+gCiKijezU0QG2+32+wwfBpbCMPyWa1Q1v4A1LzfpsswJM2sWcNPMJrppgX4PiHqQfWZWKuLsWN0q9IArQAjQaDQaBfKJiDws4EfA"
        "dA7q9fq27LMNXAagXC4POedmVPV7EAT3VfUY3R+0p6ongiCYVNUfqvqiXC4fYLO4Wq2eMrPrZnYBCM1sDvia6XaJyFGgIiLPkySZ6nQ6r/PZXr8R"
        "V6lURjzPOwTs4PfzWErT9EOn03kLxD3m/r1+AW90y1C0uxfIAAAAAElFTkSuQmCC"
    ),
    ("copilot", "paper", 23): (
        "iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAABmJLR0QA/wD/AP+gvaeTAAADEUlEQVRIibWVT4gcVRDGf9Wve3Zedc/s9jpZL6LB"
        "EBZjJBcRPagkIQgixEOiXtXDKijJ2ZOoJ48BDwGJlxxCvAiSIKJLgkZRUAlJPIgRkYD4Jzu7cXp2Z6any8P2LrOT2dnNIXVpur76vve9et314C6G"
        "225ho9Goich0r9cD6G6HI+PAOI6fAV42swPAjgHoLxGZB05lWfbFHYl77+8TkVPAoW0Y/NzMXl1eXr4xDNzWFu/9cRH5BJgF/gR+AQqgPlB2A/i1"
        "NLdPRF4Pw7CV5/l3m1pQ1cOqaqr6off+/gFIVPWDEjvBwI6r1epOVf2oxJ4bJ35eVX9gRLuSJNmvqlatVp8aQRVVvayqnw4mg6GiWeAbwIbZZuYA"
        "wjAMR4gbcAl4aJx4ICL9EWSKothTPmdH4UDO0Bmui9dqtXuAGTPbNYoZBMGRcgcvbCK+G5ip1+vTa4m1lZIwDN8HHgd2RVH0t6pe73Q6K0mSzERR"
        "9K6ZvQicF5FDYRjG3vufut1ue3JyMnXOvQK8CVSKokh7vd4FoCu1Wq3R7/cvAnuA34AfgSNDrvrAe+12+21VfQd4a7gFInLWzB4FHgSuOeeeljiO"
        "z5SuAK612+29cRw/YmaPiUjDzP4tiuLLlZWV39eEqtXqziAIDpb4P0EQfN9qta6q6lXg4XKxM6GZHR1uXpZlV4ArABMTE7udczuAdXERmen3+xc6"
        "nc71TfqPmR0NuP2L2RDOuY+BrwFfplRELjnnzo7jAW6scOlSgUqaphWAqampChCKSLIVNxCRi+MKzCwHrNls5gCLi4v5atp6W/Dmg0qlchj4rMyl"
        "QzOFoijmynPJylTLzF4ys7nBupKXlq/n4jh+fg0T7/0bqtpU1Y73/nSSJPvZ+jJxSZIc8N6fVtWOqt5U1dcoZ9OGAVWv16fzPD8GzAH3AjeBr4DL"
        "wB9m9p+I1IAHgH3Ak8A0q6P5ZBRFJ5aWlprrjjdxFMVxfNDMngWeYPUH0wE8A34WkW+Bc1mWzbM6WzbE2GtuMNI0nczzPIyiqLewsHBru7y7Fv8D"
        "JUYAcHZh5HYAAAAASUVORK5CYII="
    ),
    ("copilot", "paper", 27): (
        "iVBORw0KGgoAAAANSUhEUgAAABsAAAAbCAYAAACN1PRVAAAABmJLR0QA/wD/AP+gvaeTAAADcklEQVRIid2WT4gcRRTGf6+ndmbqTU8PO2LAVUy8"
        "RCNqJCEGzSIIEln/ghhyUBGNqGDUnASJh4CgoOQm5Cia5KCXhawkouBJCAETyMU/YETBhKjrTka3e2d3dud5mGrZHWdmR7zlg6a6qr7+vldVr6oa"
        "rlbIKCRVnQAeBe4CrgfGgTngF+CMiMykaXr5f5mVy+VNhULhHTPbAxSGUJfN7GMzO9hqtX4eRBokMKaqL4rINLANiNYJOhKRO4B9xWKx0W63zwOd"
        "XtK/RhbH8bWdTuezYNIGzgM/mVkL2CEiN+dcM/sO+DqKopKZbQLuBMaAs1EUTc3Pz/8+NERVPaGqVqlUDidJUu8dgaqeVFVT1ZneEddqtfFKpXI4"
        "9E8PNfLe36CqHVU9MSSYfSGYZ4dwPg06E2siXV0Rka10p/bkICERWQqv7SFxnwo6WweamVk1lFcGqZjZxlDeOCSgRuAkA80IGSQiCYMxGcpdQwLK"
        "v18ZaBZF0ROBPEkfxHF8G3B/qO6O4/jWfjwRuXe1Xo58nznv/X7gFaAgIrePjY2VisXinPd+yTlXc849CHwEVM3sXRHZZWaPOeculkqlP8rlcsk5"
        "d4tz7gDwAt012+ycu7K8vHwWMKG7gaeBh8KojonIdmBLn6AzEXkpTdOjlUrlGTM7Avg+vG/M7JyIPBXqM1mWPe5U9c3cKEzBhSzLnlPVKTO7W0Tq"
        "QMfMvheRT9I0vQSQpumHqvqFme0Vkc1AZGZzInI6y7JTqnpwlfkjqvoG3vs/wybMn0P91uG/QlUP9eg2IxGpjvDhDlW9pKpv9bS/raoXVXX7CP7J"
        "egcsAGZ2D3Ad8HBP1xQwMSh7exEBNgJvvXtvlHvRIrrpPFxJpBVeF3q6WqE/G8HsA5dl2fOqukh3bwBsBBywnLOyLDuqqnW6Z95qvCwiD6Rperyn"
        "3QWdHEeyLHv1n5r3fq+q/hoy5wfv/Wt9rpihqFar13jvD6jqhaBz2Xu/J+9fM9fj4+O1xcXF14H9QAIsAV+a2efAmWKx+G2z2Wzk/CRJ6u12ewuw"
        "U0R2A/cBRaAJvF8qld5rNBrNvmY56vV60mq1ngaeBHay9gxdoLtWHiivau8Ap4Hjqnpsdnb2r17ddbMojuMNKysrkyKyzcxuEpENwWjBzH4TkR/N"
        "7FyhUPhq3d+AqxZ/A46UKJNTgwUwAAAAAElFTkSuQmCC"
    ),
    ("gemini", "any", 18): (
        "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAABmJLR0QA/wD/AP+gvaeTAAABaUlEQVQ4jaWTv0tCURTHv+e+Zz5LoRoL/4B0T7Gt"
        "gqAhaCyaGpob9LW+VeiJi4NQtESDS0+DCBqckqQ1/4F+LUIR+QpR72kIQZ5PL9IZ7/nczzn33HsBRRQPigHLquoqTqiA7/nF6NxPa0HFKStBypWe"
        "5A6Ap391xIw9EO2qOBqXtI+cFElxB4CFROLQ3nqYuKOsWY6QFCf9glLgrGCVwhOJsmY5EmByACwNLMfbruGMkg2J8mknEWCqA1j14dfarnGfM6+W"
        "vQmyrKo+0/qK6oJSDOyAeROK2QFgEF1D4oL0bu3TmH0RsUaTiTXJEgxmTSEYUDERMfc6UxxrNHmocj7tJCSJUwBx/1bwqEnse2/Q9wgFqxRuu6FL"
        "gNc98G2Xg9uZ4w3Xu2fkLP5kRh1ArN+J5GDSTzJWBAC2WUkSowYAqgepDDtdvsllKhUVp/60wDmDOv8WCV2rCeauklMB0++vzx+h8JuK+wUSiYj0"
        "7eMzIQAAAABJRU5ErkJggg=="
    ),
    ("gemini", "any", 23): (
        "iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAABmJLR0QA/wD/AP+gvaeTAAABxUlEQVRIibWV32rTcBiGny+JNZ3SMTwShgw83J1s"
        "szuRYmG7AQ8GdZvLYGLAYffH2IPpHagbGygdFQ97GYIw8c8FiJZuaZfs80SGCzH5Bdx7mLzvw0PyC4EC8f2uW6RvFSlf7/UnLw1uWVov0hfT4ovV"
        "tzeGkfPNCZ2bCztTv4xkTOHDyJ4DRuJydM90Y2T+vLFfxrn6CWRckCM7tCcXdqYGeTsjc7HdxyDjAIrejtzTNaNdXiF42K6KyruESCyqs41ns++z"
        "tpnmf8B7KT1bRQ5aS+3prH2que933Uq/9wjwcgRi0KYTXllPewcX4Bsr+6MlLddRXQEmsqwS+azK1qkd7nmbtZ/n8KbXGSsN4wmxqCNyH7hWAJpM"
        "X5GXFtZuaOvXC+ZNrzNWinReRBeBWwWgXxANBpb9enVj5se5eVrT97vu6HFvTRUPsDOg5s88mdZSe1pFDoByyu1jOeNuI6h++Nc+/5wvH84ItEme"
        "8zPuZIHB4Atd3K52RGXz72squp4HNoIDaHzyBPgOIMhRb2Tw1GRnBH/Qqp2ABgCIbvl+bfjf4AAlJ34F9IforummUILlw+0i/UK/OWJ9c2nwXqXy"
        "sUj/N5hsnf4dSXfCAAAAAElFTkSuQmCC"
    ),
    ("gemini", "any", 27): (
        "iVBORw0KGgoAAAANSUhEUgAAABsAAAAbCAYAAACN1PRVAAAABmJLR0QA/wD/AP+gvaeTAAACCElEQVRIib2Wz08TURCAv/dWiLVW400jWg9eDUZP"
        "xqBGj/zyUv4DtaRebFPQ21pCTAXLQbHUP2HxIBbjDaMYT6Zo1JsJkNjEm0kphCrd8YAxNLLp2zXtHPfNN9/MvuxkIUDYttMZhNNBoP1rnSfbJtOW"
        "1dsWWeF6oQORhBNzrJbL1g8evgJEy9FQT8tloOIAornhm/STPJUunhHk/R+ujqY7mR34YsobT+bEHEuQRzsatHAlb9u2cQ3jxHI0NAaca3yqeiIb"
        "Z23TGkavcSpdTAjy0CNfBEmkJgbz/yVzYo717cTeDHCnSa6AjHet1Oyh2aG6b1lu9NkpXJ0Hzjfr+G8x4e0Wejg92fe5qcy2X+2JbFQvapFrAjGC"
        "bZi6gqcIT46ubr7eOam6d3v+UMevrSOWVn2CugkcCyDwilWUmlao+U3N938mO7BevQxuHNQgwSZzQeZcRf74cm2hYTIv4sFosVu5Mo2POwNZREsi"
        "mb36abdTz85T2f6PlXDpgig1Bkgziyi5WwkvXfISgeF3lhspxhF57JEvIgynJgcKzeoY3Unyfv8MyPhuZ6IkYyIylgF0rdRsRL1rFPFmbd9SxrSG"
        "z63/4rRQL9HqrQ9wa6L3A/B8u00160fkWwagtd5euCIzvlm/QOhHeQFYroRLi37ZQJEbmUsF4QL9yrl1edk2WTXy82sQ7jfv0LperpjSgwAAAABJ"
        "RU5ErkJggg=="
    ),
    ("windsurf", "night", 18): (
        "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAABmJLR0QA/wD/AP+gvaeTAAABsUlEQVQ4jd2Rv2sUURDHP/O4eB4Y7nK7d5iAnY0E"
        "FewFxc5WOyVEBMFCBC1sUwiKpVj4ozHBUoiQPgTSWImIIHjgFQf+2H379jgIkQ1vx+LWsLdc8gdkuu+bz8x3Zh4c3UjTtHVQTlVrzrmzqjpzCCNJ"
        "kiwa73mvqmYa4NxwM8/lS5IMPw4Gg8a0RkkyXFM1Xw1wxbnh/SoQRTtdVS4W8kKjceLpAUNdAzBjd544586Vs8bsVqe8F0Xu6pRGBsCI8AOoey9r"
        "vZ7WK1AKvAV+AmKMvBmNRkGF+QusGu91GfAinG+308dlQkTuhuHcrTw3l4AdYCHL/MtJhpUwnFs23W57G+TZeEV5EMfp5TFw7JT3+gug2232VOVh"
        "UXvd2nQJIIqik6pq9/cLguYK8KlYdd3adBXy9bJzp9N6BWwU8rW16TtjZrZBzH4jEcnA3wR2gSawBCxUr7q3V7sN8huoAzeA0xMXBwjD8BvwqFxY"
        "q6kv6/n52Vg1v1N+Ux0zE18cBK0XwIdCfs+y7HN1qk6nvQE8L+QfkXyryvx3kCRJFvv9/vGpQBHW2jNxHM8exhyR+Ae4f7Cux95/ZAAAAABJRU5E"
        "rkJggg=="
    ),
    ("windsurf", "night", 23): (
        "iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAABmJLR0QA/wD/AP+gvaeTAAACL0lEQVRIie2UPWsUURSGn3NH1hg1u7Mzu6sgSSeC"
        "EqzSpAkWio2/IKLBzkIQBW3ED6w0WGghSFTS+RP8KCz9KhTRRpQlCDG7M5lJNlFJsjPHIjPrbthJ0miVt5rz3uee+57LZWBL/10zMzM7N8PVaouV"
        "MAwLm2FV1QRB0G8sa/szVbXWgz0vvGNZKz+iiJrvh6fXYxuNhuP7c+/jWKaMCMOzs+GlLDgMwwERzgMC5EDvB0FwKItfWorHRBgEMKuWXPf9+aGM"
        "EfOdjvTEsTypVqs93XgRWleXNGcb6OT09HRvVqI1OtjXl7+xEWSA70nGA7ncjlvrsO+AT2mhKhc8LxzJYH+DPjcicgbQxDwbBMHxtaSI3nZde8hx"
        "CoPA4zSYCJPdX5AZcd3iMeM4hRfA3bRPHMvDRqPhplizKUbVPF09RDSOV84BX5Pl/ijiXntbVQ1dN/8WkjtfWJi7DHxO1vcuL0cT6fO0LE6oajoZ"
        "5XJ5USQ+CTQTa9T3g1GAarXaI6JHWxOnH/V6eNgY3gC5xPoCzAFDqhwpleyX7Qk9L7wmwtWkjFV5JcI+oNd17XIr+Woi+wPIlbb9+4GuzxPAdQs3"
        "QV4npRFhGBhoZ0x74Tj5caAjYZZEpBlFjAILWUxHcxGJLYsxYL7dtyyd7ba5Uil8U5WLna4GXZsD2LY9BZwCfgKoMlEsFj9mpSuVCg+AR0n5CyTz"
        "V9JSvV7fVastVjYE//J7PM/bvVl+S/9GfwBkdMrK3IXnMwAAAABJRU5ErkJggg=="
    ),
    ("windsurf", "night", 27): (
        "iVBORw0KGgoAAAANSUhEUgAAABsAAAAbCAYAAACN1PRVAAAABmJLR0QA/wD/AP+gvaeTAAACaElEQVRIie2UP2gUURDGv3nrxT/o5e7eHhoiB2ql"
        "oCCSRgQLBcFSFIQIVpJKDQYFLQQFNViohZJKjahgIXYRwUKxSGGIBBEUQhRET5L3ZzcIBom3Y3G3ub27zd6mvw8WdubNt7+Zx3sLdNRRkmZn/a1p"
        "a8vl8jpj5g9Za3euhGGM2Tw3Zw8Lx+E3nufl2hm01r2ZzNpPzMGrIKCPSnm304C09o4wixkhaEwAKFUquNvOxOycI8KWMCbCoDH+sRS8mwC6AEDU"
        "Ev1K2eNJDiLa1NoAj2ite9vAesKXEAYiGrHWllJ0GpUEnFFmpjTFAgDX3nNBQA+YWSQZYnTQGP90KhgRXkbiA9b6gwn1M0QYAugGgIVIftgYs2M5"
        "ExHGiOgUlFI9SnlKa4+rj12IO9pae6PRbTbGP1r3eKy194GZu2J8r8NtFsVi8RcRBiJ9rKlU6Mn0NK9u6q9cKBS+h5GUuecAHkUKdhvjXY2Za4KI"
        "GKgdENfNvwDwMDL2rkLBvxbGVTD3tW5PcIYZ3yKZ80p5++tTzfcx15teOkVKqQ1CrJpiRvhHYQCPAX4PiH4i3ihlflsz0Fq7LwjoLQCnlppnxh0i"
        "/gvQWWY8LRbzQw0wADDG7GUW7yLGyBT4GgerTuBfB/hi3BozboWwhmMupRwHaDjOlCQpuy8DmGhX13KnpOy+AmByJTAi+gdUTqLxOrSHEdEiUDkB"
        "4E/T0s+kD7mu+xngCy0AgR/LwmrGLwAPAFispX4T8aUkGABImb9HRM/qjWMKCO4vxUlma22J2dmeydBkNpvV7WChlPL3ALzedXPj1Z3qqKMU+g9g"
        "7gXWdL2rRwAAAABJRU5ErkJggg=="
    ),
    ("windsurf", "paper", 18): (
        "iVBORw0KGgoAAAANSUhEUgAAABIAAAASCAYAAABWzo5XAAAABmJLR0QA/wD/AP+gvaeTAAABjUlEQVQ4jd2SMWsUURSFvzfu7Mw9dxYXXDBqq4UR"
        "rW3iD5D0FoY0gp2glT/Bwiq1jVE7C8HaSusU2gQRTAwoAdFYDLrszPBsZmUdx/0BOcWDy/veue8eLhxfjcfj8ZLrgbtfBtIlTCiK4hJm9gpI+gB3"
        "fy0pStoBrM/FzJ5KikiKZnavC7j76dYkSoruvtVnJOmnpJgAhBAeuPuVRSDGmHTqO5Ku93gl8+MjkMUYnwBZBzoCHgNfgAA8Go1GpzrMFNgmz/M1"
        "SXU74sOFL58xsxsAWZZdkFS2Yz7vZHQX4ERd1wdpmubAWgjhapZlb2az2f5gMFiNMU7ruv7UNM33NE2/AevA6nA43Kuq6q27r4QQVqqqejc3Hkra"
        "aTv+kLQt6XOe59c6wb5smamZPZP0wd03/wQFzJIk2QB+ASeBTeDsP6kmyS3gEMhCCDeB838lDlCW5W6M8f7iwxBCs1iXZfkVuN3xb+hRkPSi3Zv3"
        "gPdB7r7VjnhoZuf6GJivPOT/AwCKorg4mUxGy5hjot8jdmnycsOFyAAAAABJRU5ErkJggg=="
    ),
    ("windsurf", "paper", 23): (
        "iVBORw0KGgoAAAANSUhEUgAAABcAAAAXCAYAAADgKtSgAAAABmJLR0QA/wD/AP+gvaeTAAAB70lEQVRIie2TPYsUQRCGn+4R2amewQUXT0HuMhEU"
        "MdrE5DBQTLw/sIJiZmDiBSKIHxipGGioh1zmTxANTAS/EgVNxIsu9gtnehm4mTKwZxmX3dlNxOQKGuatfqr67aIHtuN/hJsLcm6h2+125+xp4zhe"
        "REReAtGMxvdEpBKRwjl3to1N03S3iHwQEUVEVESuTIM7nc5SYOo1TJLkcIuR1Zq1IXcjjuP+JDiKol3j51VV9QToTOJVdTS6uvkOYB2QaY7G4lAc"
        "xzdnQRbYBDDGHBSR2y3sO+BjLYwxl5IkWZ7CDoFn1hhzHtCQvCAip8ZJVb3jve97748Aj2tjVVWtT3pBqrrsvT9p8zx/boy5XxsC1tI07TVvF0XR"
        "07rOe38R+BL0YlEUD5qNjTHfh8PhWwgzz/P8MvAp7O8ry/IR4Xmq6unGzQAyVT0DbIVmA+fcIOx1VPXE6KD6wzl3VFXfADtD0WdV/QH0rbXHsyx7"
        "0XQoIteBa0FWwCtgPyDe+z0j58H9e2PM1cbcDgATnyeA9/4W8DpICxwDlpqMbYo8z++q6l8OW2KrLMuBqv6aBtgxXanqOeBnM6mqXycVF0WxYYxZ"
        "HWO/tVoSkRURycJv/LAV/sOvBTYXkZVZPEDinFuYBwRwzu3t9XrpvPx2/Jv4DSrVprRlmBfeAAAAAElFTkSuQmCC"
    ),
    ("windsurf", "paper", 27): (
        "iVBORw0KGgoAAAANSUhEUgAAABsAAAAbCAYAAACN1PRVAAAABmJLR0QA/wD/AP+gvaeTAAACM0lEQVRIie2UPWgUQRTH/28PN/ve3MlxHmiIpIid"
        "oCCSRg4EFexFQUjASqz8gKBgIyioaaJ2dhoxYiN22tiIhYXiR2ejEcUP0EKU3Azxjn0WzobJeuxuau8PCzNv3m/+8/UWGGqoAtWSJJno9/s/KuaL"
        "MWZPHMfS6/W+VTVh5s1xHHcgIh+azWazAjAmIosioiKixpirFY0OiMiyiChERJl5oQwyxsxlRtnHzIfKOBF5m+VHAEBEU8x8uAhK03RTPkZE15l5"
        "rMRvNGtEOXC8bKU5bSCieQBUJTkCoL7dBHAjXEBF7WPm41XNHmYdItrLzKcK8t+p6gyAywBcwM3W6/WtBdwDAEchIqMi8j24eGeM2ZbPFpH58JiZ"
        "+WDuwbwEEA/gHsEfc2St/aqqx4LxRFUXAIzkuC/OuY9Zxzl3D8CtYHwHM18YsKvn8FcVefA+gJtBwnZmvhj0RwBM5mdJkuQEgPdZn4hOJ0myO9jV"
        "JBGtLHrlFbXb7Ya19jWACR9SALcBPAMwBWCjtXZL3pCZO0T0GEDNh34CuEZEy6p6kojudLvdmVVmHtxFRE8CMNTiIDO/g0sAzg4aI6IrmdmqZ+6c"
        "ewpgdhBUJGvtOfy9m0L9U1PW2vMAXqzRrx9F0REE5VDJDECvVqtNA7BhkIg+F020tLT0RlXP5ONpmn4qXaoxZlpEfvsf7i9m7pRCABlj7ga196rV"
        "aq2vwAHMPG6M2d9oNNqVAC8R2elLYN1auKH+c/0BMoadVD4qKFUAAAAASUVORK5CYII="
    ),
}
WORDMARK = {   # (theme, px height) -> PNG base64
    ("night", 13): (
        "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"
    ),
    ("night", 16): (
        "iVBORw0KGgoAAAANSUhEUgAAAD0AAAAQCAYAAAClUHcBAAAHpklEQVR42q1XXYwbVxX+zr3zZ68dr9feTUrSpEFJ+WkIaVIiJSpKBAECkQKi2ryU"
        "tg8tEiBAIKqiVkhrV+kDTcQTkaC88FaUvABCKCqCbhQpoTRCVdgKKYlWZDfd7K7t9dhez8ydmXsPD7aTJc3PLnCkkUYzd8495zvf+c4dqteb/wBg"
        "AQyACGACAIAMQGmxWLB8f+lHxoioWFx3yvc7KTNLIiZmCCIY1/WkUupauVz8Sr3e+sHQUOY7zEAYdk+XSsWf9NaTxiptsL5WWzqay+VOpGlKSoV/"
        "K5dL32BmIiLG/2BWoVDYwdzzoZTC4N5xHDAzhACYxQYhKJBSfHxoaAiWJUFECMMQWmt4ngelIrsf8ibPs7cDQBCYRwBgcnKS1hgXAQCRLHue/WiS"
        "SIRh2ML/yaxWqzXFDMnMQgjaysw2ESGO4xkAbdvOO0Ri3hgTpKl5v9vtpsxsAZwA2AGA4jgmZpi+z1SplJkZRBTfb/PTp1mOjwPArW8FepTDSl9J"
        "koCIFDPLHhEYAMRa2LPSRKk0vGtq6r2dWqs9zJh3HIdc1yXm9PlS6U+PT09Pf7pUKvxxdLQ4efz4qzvn5wt7R0eLO5jNr7PZrCQiY9u2AMTrAGCM"
        "sahvg4rdg8Li2DHSRKSJiPuXJiLTT75X7Nu+MHg/WPtfV3rw8ZUrV2Sx6PGKoFKiY3oAKwBUKhUQUTw/Xz+UyWR/FoahKZWG7Vpt6dTYWOmXACAE"
        "9Cp6VhCRmZtbPJDP559PEvUoIIxlyX92u+03iOidu1G+VvO/5brWs8YwkkT/7u233zo5Pj5u1trjFjMLADw7Oyv+YwciYmbqo26YWVQqFTQajceE"
        "cN40xhjP80Sj0fzt2Fjpu8zsEpFabcKLi41v5nK5N6SU8DwXxhgIIfZJKZ9tNPxnSqXh3wBGCiEQRZEGsLdYLOxnZiilUCjk9h08eMgiotfWKpQC"
        "ABMRa60/hFYfwcFzqlarhpleGR7OldM0tYhIOI5n37ixsH+VCRMRmVqt9hEhxCljDMIwRKvlL7Tbbb/T6aTGGMsYc+rSpUs2MydEBGZm13WtZtO/"
        "4ft+K47jdHk51ELghampKYeIdL9At/cCiCcOWNxvMT49Lpl792INrDDMTEqFL7danb8LIa91u0Erl8scyeeH/rK42Nzdx1E8AGQA+ITrupFSqg3w"
        "v5QKd6Qpf1ZKmSqlTCaTHdm2bdvDRBQCgGVZMk2T2eVlfIoZT9u2bcVxLAEqrV+/vtxvPVqZMAFM1XMp9YtGx87oHn4ga63Ct3Hjxpnr168fUmpz"
        "MDLiP93thr/KZrNukrR+COCZ+4nXgILlcvk8gNLcXMYGmuVCoWAFQRDHsfJt29kAgNNUeEBPUhzHoSAIZrZuHfHn5pamwjBMHcex0jQVcSytgd5U"
        "q9VbCfOJnUOg4Rdh+AgESUg6j675KdH5m6tOuk91DQBbtmxpAkC9Xv+rUoqEkMzMO/rqbe7nZ2JiQhBRfOPGwv7h4XU/jmO5W6lkhMhyiEgmScKO"
        "49DK0dXXUouZqVZrO/dq3wF9+eQXhsDRWeTsJxGlvZeutRtpfIRP7DskVntQaDSCh33f3+P7/p7l5eWHej3kgJl1TxaQ65Pb3NnH+XyemJmYWVYq"
        "FW40Go/lctlznucd9Txvk+dlskRkDUbTA4C/t1UOSCIwOPo28s6TaCuFRGsk2qCjYmSsbWD5ulil2MEYdTyTyV3K5QqXgiD+fqVSob6YSWYG892C"
        "FExEPD09fWus9IfCU/l8zmq323EURXPLy90vG5PsZjYLtm2TMXxnsgCQAoBtOynzvXI/NwD8MBJtesdrkgAJENmItAHTgyt99erVAfptAEYpxUR4"
        "vFqtGtsWH8tms8QMJkK7B85tcdSaJTPLXbt2WcwsL1686PSqT6NJknImk3G01u+sX186OzMzOkUk5J0JERGSJIEQYqznszvmuq7sdxEb013BrIlV"
        "8JbZ+tBQ6dldqsbvOo4U7XY7JqIv1uvNSWb+ZBRFSbG4zlYqenfADCLiTqejAT5arzcvj4yURaPhp088sdep1ZpniHjecSxqNv1UCHFocXFpgqj5"
        "GcfxylEUpY7jyEFAROA0TRPLsrbX680LzPwQM0NKabTWnU2bNtVvi/akBGBg8Ac48vOIdAyAwCCAU2RsG934rHUHqq7ruiSlhFKBAIAPPtiumZlm"
        "Z2fPAHiuXC5+zvc7yGQyB5RS8DwPvt+Z15pO9sGRti1ICGG5rjts284wwNBaw7YlAN4tpfOKUvFx23asNE3zo6PFitZAu92G67qW57kIw5iMMZYQ"
        "ICmlQ0QolYb3dbsRgiDg0dER0WjEbxJRNDicMKB5AgKh+AUo/hKG7MOINcAMeLaNIL0MNi/dSrrb7Zpcrvi+UmpZCGEAuwUABw/2hGnz5s3hwsLC"
        "V1ut7qtCiKc6nc4G27a6cRxf6HSClzdv3nCtz5WZJDFXtTZJGAYyikLTEzHSQM4iouvFYu69mzfrL+Tz2ZeMMR9tt7szSiU/lxKHATwShiFLaQeA"
        "WUoSc0VKiSRRlxuNZMFxnOdc10Wz2f49s65MTEyIwQ8LAcxVgHAu4u8d/hq2BC8C+DqYbaj0z1im16h6of5vC7xPuj6jW2wAAAAASUVORK5CYII="
    ),
    ("night", 20): (
        "iVBORw0KGgoAAAANSUhEUgAAAEwAAAAUCAYAAAAnStuxAAAKDklEQVR42r1YeYgkVxn/fe+9qq6qPmfniK4ad40aUePBghjikREjcfUvcVYFD9Co"
        "AU9QiRf0jHdAo8R4IOJ9MSOKEI0HOCy6ikc8iHGDojuK7sx0V1VXd1d3dVe99z7/6J7J7GbX3Z2NPmiK7urv9773fb/vehSG8W8B4QLMzCCcYxGx"
        "KZerMk37v5qfP/DaMOx8qlKpPjNNe4aZ5AMlrGk0DsgkSb4yPz/z0SiKXlarNd6VJEneaBxwe73k9tnZmc8zsyQig32uHflWK7ppZubAm5MkzhuN"
        "htvr9T8wO9tYvVz8cy2llHsE4KlhCEJIAAwiAjPDGANjDBxHAaDhRFE80XHkNUQCSsldWSklmBlaaygFAPzYyf/pkFLiGiKCUgAzrtrxxWXqT5O9"
        "8SilcA1AUEoA4Ec+SPgPNFgQ+LvYxmikaWqnG7GUUlQqFRhjICd28aa+9YQAgqAMKQWEEBiPxxgMBpYmqzAGu95l5sIYWAAjreERIX8wDyGEyLWG"
        "JcLIGHjMKPA/Wqrb7d1BRCWAtbV8hZTiRdZadhxHaK1bSdL97uTMFUnE904N9sUsy+8eDIaaCIoZOcCP9Tzv+ePxmK21JCUkM9q7UU0QAMT0SRcZ"
        "cgKAAGAB8NramlhaWqLl5WW7srJiz8gaBMF8Pz4zSwCCmWmKwURkL9tg8/Mzb9r5sr2dXAXgRQCs53kyTdO/LCwcuPlsofn52c+e/VuSdH82DUld"
        "q9WcOO7enaa4bXIaofeRn8T0gHsPac4y5nnFp+w2e+WYmYiIL8tg6+vran5+XrTbbSsEGnsUAtHkfbVapX7/CF9//USRqfdoY2NDHTp0KI+i7vfq"
        "9dozWq1IB0Hg5HkeFcXo2OHDD0l24PZjrK2t+JogKL2iKIojRPCJZOw4zok4bn2FiP7NzOrM4rSzFXMUJS8pldybisJ4Qsh747jzCSK678Ew2q63"
        "trc7T4mihNvtWGdZzmHY+cWOZ84vE33QWuZ2O87juGvSNBttb0c3AsCpU6c8AAjDzluNYQ7DONOaOYo675tiqPPhttvxG9I0GxvDPByOud8f8mhU"
        "sLXMg0HW3txsvXBHJoo6K1ozt9txEcddDsN4M0n6PB5rHg7HzMycJGnYbrevZma6ADv/e768jHJuo6hzU71ee3ccJwUADoJAZNnwc1dcMftDADh0"
        "6JDZD2673XlOtVq9YzweO1EU53mew3Vd9Pt9DsO4YMac7/ur7XbvcQBg7f3nMMbAdUsP8f0Ao9EIaZqadjse1+vlWSL13im76P9qsN1uy+IRrqsg"
        "hHAqlYqbpim7bukVSTL4/tZW/4q1tTW7v6rHtziOgrWWq9Wqq7X+a6/X+xIRZa7rOsPhMK/VKr4Q9nV7z0FELKVEURTjXq/35aLQvwuCQBKR6veH"
        "zMzXMbMzTSt0bqeBuPlsxU0IBohXlySvLu32mmpfzc9kQ0FEzVYrDIKgctNgMPgzM19rjGnMzNSOFkXnq0tLS8+fGNbQpeBGUXJgOMx6RERaaxDZ"
        "V83Nzf4yDJO7gyD4pNaai8KwtfbxZ+VIU6tVnU6n+9n5+Zm3RlH0CK2LPwkhqsYYAtA4fbpfBxCe01hNCCJY4Pj9RerYmtl9twKr9ssuIrLTBPqO"
        "06dP33Hw4MF/hGHykXK5cksYdsblcvmGdrvzDADHiaS4FNw4jp9bqfjmrrvuzCqVijp69OiYmUUc9343Ho93GEUApp63ewoVQUr6GzPLra2tWEpE"
        "nufVtNYAIJXK1PmYRQTLzSc3UG/cDMs3AKiAcApsv0Zv//mdzCC1zxymzqym9A9mpna7832t9S0AyHFcZh5cC+C4EBefM6ZO6J48efLg0aMvvFlr"
        "8/Qo6l4ZRV3JbBt5zhdqKcDMLhGZdpsF0Lng3txsCqIVyx97+qMB906U5NXQFmAGhHgahHwJ33rd7UQn3rLfkDyjr1pfX1dEpFutzkDrAgBICJAQ"
        "9NBJSFq6lHYiDMPneV55tVz26nluYIyF6zrQWqPf718U1DTHsrgobq+Am0suis1voSKvRprnACQIBJgJfcvum/nWZ/1dXaLneXOTy47TeTUzl1y3"
        "RHmeb87NzXwDABwHdicsmAEi8qejC18M/uTBpTCMP+04Tr3djsdSStday8MhNgDyhBAHrb1gLbl4Rq8uSTq2ZvjW7efCV0cwKDSI3LMKo8XYWIDf"
        "fSkMo4nnknnXLd1eLgcQAgjDfHtjY+PbzKzDsOuUSmKn6YW11pyHYWJ9fV1tbGyo9fX1vYqZTqfzOKWcq7rdrlVKulKqgdbm2GiUHi+Xy9cJ4fw4"
        "z3N7f/46Zz4yzKzuuy+kuTn53617b2uqGz8Ngs5zXwMBwwBh4VIMxgCQ59R1nHFLa31gOqB75XJ5hog2W63o0aVSBXk+tsxgIo7PZhgRQETDxcVF"
        "DeABI1MYJvOe57DW2npeoNK0f9/CwuxdkyY5zqpVhTzPL8BYrhORDsOQAKobY0CTMcDa89GTmC84j9AlthXTsOmGYdIqlUpzWTY0vh/UjTFfCMP4"
        "B4B4W57nsJaFtZaY8adpLtn11HCYwVr74lYrfjgR1HReZN/31WiUnQTMr6aMFKNRxqWS+5gwTG5gpn9KifcwA8znzYmy309BJN4Yhp0ugGs9z5vN"
        "ssy4bkkAJh2NRr0zJJ6wwNPm7xewTDh3W2uhCNC8da7RxAKwOzllT6Ln9fV1tbi4qMOw84UgKN2WZZkZDAa2Uqnc6LrujYPBAFmWFZVK1en1etuu"
        "K380wTSGGZYZlGWZ9TzvqZ7nP3UH3lqLUklhOByeYjbfZM5zpZTSWlshRJ0IP2Y2eblcc7vdLgshdvTkPcXaTiIgt6VSac73/Y8bY5CmKQDYcjmQ"
        "RZH/8fDhw6PV1dXdqyc6tma42RS48s8/xamtE6i616GfF6DpxShP70BcKVAUK+Ks4VX4vi8cx3F83xUAeXvfLy4ummazKe655w+fjOPuV+v1uuP7"
        "vhgMBpwkidZao1arOdaalIhe1Wg0YgCQUkopIZRSThAEAgCGwwGGw+HuZzye6L+wsLDJjM80GlXhOI4sioKFEKhWq26v14tKpRI5juOUSkoA7E0v"
        "KF2lJvjlclnkeV5kWYbBYAAiYt/3nSwbaiL7YQC0tLT0gCpJx9YMWLwUWfEbBI4DRwgoIeApCSUEBsX76Zaff+4MhrkuJVk2/AMz0WhUCCL8HgCW"
        "l5d32MbLy8uYeueVUdT7meuq10gpnmCMDZSSrdFo/Mter/+hK6986K+nY0gB2H9qbe/RWhutzbmStTVGCwB/mTL77Z1Of1tK8WoAh6VU3TQdfEcp"
        "+rox5jZjrBiPjQDEH6dX6H/TGvdorQvf9x0hxB1FUTzJ87yXj8ejAMDJXm/YfNjD5k80m01x9rU1rUzYT3T8X9w8cj0qlddD8AvAXAfjryjsF+md"
        "J37Czab4D1+J+Bu4yI/bAAAAAElFTkSuQmCC"
    ),
    ("paper", 13): (
        "iVBORw0KGgoAAAANSUhEUgAAADEAAAANCAYAAAAAJIbKAAAEqElEQVR42pWWX4hdVxXGf9/a586959ybCTPVoVjTGFu1RURqEV80RIuIQmkLRmn1"
        "QRDaB7EESimK0EaKD0IfNBBRCi1WNDpgifTBIoglD30oTfFJsBatWpxOmHRmOjnn/jl7Lx9m33hIZ0y6YXMva6299/r29621j6qq+isQAAEGODAF"
        "eu7+I+ANST8EZkCvE+PufhS408y+k1K60Ov1Pr+9vX0x7+XsPwxIg8HgkJk9L2no7o/Vdf1UziXyLkYh6UPsZnTZKAlJxBhvBFozOzL3d+NijFVR"
        "FNcBh4DFtm0X/k/Sc/CXAbp7H/gwEFJK7wWKPHk3QIoY471AMrN7Jd2VUtoBHgIumdmfU0pbMca1zMT7JT0B9N19czqdrhVFEebsSfL9bj3P7lC2"
        "TYBSUgO0eXINbP4PxHg8PgNQVdVHgLuBSV3XzwDjTty/c8zvgEG2fRPYdvdSkvKh7JVoWZafAu6WtCjpNXf/ZV3Xa+4eMkgBK2VZnpB0C/BsXdfP"
        "XyuQIifVunu1mwuqqmqprusLHfp7ZVmeBu7Mt/dI0zTPZl+7z94BiMPh8Gvu/pSkXsd3ot/vHzWzJtcekr6Xzwd4oN/v3zGZTP54ZY24oz8dIxxb"
        "wVklCdxyQNulW9Lc5kAcjUZD4Ev5EAO+UFXVbdkf9pPQ8vLy4hxASmnN3c+4+1jSoRDCw0VRNJ01r7v7r9x9DLiZ3ddhcxfAo5iEf/YFWq0SBe6P"
        "YsVVmHIg7OzsbFRV9UXgGPBpM7snxvg08PE9tD5f5zHGkFL6bgghAefqun6pqqqXgE+4+wfath1IaiWFGOOp8Xj8RFVVrwI3S1rq7IWDdJL0t68P"
        "V95zkM+RFP9ehz/o5NZmcQ110wLUdX0eOD8cDs+nlO6S9LEDBw5cF2Ns9gGhra2tt4BTZVk+ADxUVdUN7n5Eku1RQw4Ed286sgLgN8cJWiWu3z86"
        "2u/p1/3A9SrgsOJr6/dXX7kqiH6//0FJ7zOznbqu/xJjTGZmgE8mk+WiKC7rNaUUcp0ZkJaWloaTyeQVSUfm7bnTwbSHBN9hPw4cXyX5t+mvz/zJ"
        "QdD1m1OfARxc0E1b0X5uV5OTmT0eQjgHnM3tcNapna6UvGmai5m5KdBOp9PbgSPu3qaUHu/1ekvAi3u9A7nFvuNtWLodE/jGdHQT6ObNiSdBIeht"
        "TjwVxkeLK3V8ZUuT9Gb+uzIcDr/q7p+RlNyd0Wi03jRNkdcslGX5DXd/C+hJ2o4xLpqZSwru/sZsNhsAN+zRNl3SHVVV/cPdb8x1NusGDEK6eCna"
        "tDB6rZNwVBiKiYld0W4FLHQoFfALd5/kVnwG+Fam/rmNjY233f3gLlYdNLOfhBDOhBCeMbOzkt4Gpu4uSaeB/0g6nPcd5N9+9t8j6TlJi4C5+wsA"
        "P3sZ9+OE0el6TeLU0kDWM0K/wEY9CfhB0fkEWAf+BVwIIcxvweq6frmqqi9L+r673wqM3f33ZvZgZmoN+Ccwc/f5K2xZii+mlE5IOgksA2fdfUHS"
        "bcDrIYRJSulVYODu54BPAofd/bdN0zydQUZWd98HHtt5ZOPN0ZaZ34er3Z6mJ1d+eunH/wWltSusPD8WiQAAAABJRU5ErkJggg=="
    ),
    ("paper", 16): (
        "iVBORw0KGgoAAAANSUhEUgAAAD0AAAAQCAYAAAClUHcBAAAFpUlEQVR42q2XXYgdZxnHf/9nZs7OzKZuTTYxflSq2Jikq2hAMaESxVXUQG/Eq34g"
        "tEUt4gcGRRFiUS+sRa8CtSLeGTFFFBRylSYUxNpSao3Ri16UWJKsTducTXfm7Dkz7+PFvlPHQ7LZrb5w4P0+z/N//s//eUdFUfwVSAEkCRCAuweg"
        "kZQCX5c0cvej7t4ASdxuQAASd3+urutPF0XxVUn3xzt+Xdf1d+L+lo23BGiLorhd0o+iTX+uqurO2Hf+h5aa2UI3cP/PXWZGBILJZLJTUpWm6e7+"
        "nn5fUha7b5N0S1y/uVvepF2Kd85L2hX/Z8j/qaUhhDMRWZP0DiCLBp9z92VJA3e/CFQhhL/FSKfARNJCNFAx4gBNLxLjDUSU3lmbimL/rtW433t7"
        "29fldF3X74tGz5RleRZ4O0Dbtvesrq6eig6uxv3vjeNxURRfkfQTd28kZSGEB2N00l5k14vw1YzuxmnvvK6yzut1uLu87aHuPbo2cW06f8YzMzOL"
        "kn7s7kFS5u5H67r+aWRIuyYN6zYDwpYtWw62bXuPpF1AcPe/A4/Udf3E1ShfFMUXJN0dx7+rquqhyBLfrNMdpay/4O4dyp1YGcDs7OytIYRj3Zy7"
        "/7aqqi8BMz1GXNfhsizvCyE80mlHBHq/u989Ozt718rKyq969G+BD5rZgU5LJO0vyzKtquoHmxXKzmG/Blr9eQEhhPBtM5vvAHP3LM/zAxt0WEAo"
        "iuItwNHOgRDCUgjhcqcXIYSjUVsmPTtSd38hhDAEGndvgXuBQXRYU4brsYOk3lWjz5K4r/VtE6wIgNz9WyGEp4Hn3H1oZofM7GRZlvui6tt1QMbM"
        "9gAjYBl4PkmSBTP7cBSuIGnr3NzcTe5e91Lvn1mWvUfSHRHwBNhWFMX8tH44SOAfPU2jGDQdp5XWSJJuUgNsNBqdm5ubWxwOh1VZlne4+88kzYQQ"
        "vgbc5e5aJ6dbgJWVlceBbUCW5/k8kDZNM06S5LKknYC3bZtPsezccDi8nOf5GTNrekxLpyMs8At3Mjvzhi2HQ/BDkpIs4fHROPxQqi5sxmnvjB4O"
        "h6/EiP0phCBfK6QL3aPmOkJmwDjP8wNm9k1gH7A1TdNBT0yv9gBJAYUQBtcik4NwuHD4TbPJyqsn3pjrtlfHwnFuGGjfpLFD5+/PF9MN5iF5nt9k"
        "Zjvi3Pmqqi72opdK2jJVc5kqO6+JYpZlt5rZaUlp/4HTA3c94K/djpBINEufv/LF7bPJbf9a8VWJ1B1VE2+25npXWE0ftA2KHZK+Dzwl6Sl3/3LM"
        "77SnsKwjhP2y4lmWfSY6PAbOA58C9rn70jq1vemV0vV0B8k+WU8IaC33JcxEdmXswfFF22ikJS1LCpHK749K/u6Oiu6+3AepJ0BJT3gGcX57BGEA"
        "PFFV1Yk9e/acuQ6AO2JK7ejtc0lhI3R4DXHH03VK1H9DGMKTSZIYMJb0iaIoTgF743M0A56M4FgEoQVuL4ri2QhEE5+0x4GLEazG3RfLsjxy9uzZ"
        "D0iajxFNpuyZALeUZflH4M2dSe5+pa7rS93eU2vngvDfF5k+dmXCOJYpOTRzubKXR+HE9INkZir/upzVaDQ6HkI4KWkAyMwOStoen6AX27Z9KIKT"
        "xPOppBvNbK+Z7TazBTPbFYXrD504SbpB0nfN7FBfsHrpo44hkvYDN/fAPRZLXwL4Rx6gPXIE216vPPxiFU5syzWYSbGZBM0Xyi6P/Fkl/o2kl0M2"
        "GAw+Hp28ZGa/nEwmF3qYTJqm+U2WZQXwVqAAlt39pJl9rq7rfwBkWbYXeCewBLzs7i+6+0sxX1+R9ExVVT/PsuwFYDcwBzzv7t+Ln6stcKlpml+k"
        "aVq4+4eAl4DH4m8vMHH3R+u6Ptz/KHkAOHUa9Bea+/ZPHk0mg1FwbgxwqQkcq1vu3flwtfRvCFaoChc/RFwAAAAASUVORK5CYII="
    ),
    ("paper", 20): (
        "iVBORw0KGgoAAAANSUhEUgAAAEwAAAAUCAYAAAAnStuxAAAHT0lEQVR42rVYe4wdVR3+vjNzHzOzyy5tKYX4wiIQtCamCZG0JmqoQfEPQyhoAlaw"
        "to0oJj5SRZN14/MPUk2tio0BBV9pjcak+MBE05hiUB4SeaVEcImGtmu33e3uzNy9d36ff+yZZbjcS+9uy0kmd+6cc37nnO98vyfjOH5IUh2AABC9"
        "W0EykPRglmUfi+P4uwDeIakAEPQbD+CeNE3vSJLkQ5K+AGAeQB3A7jRNf+jnFlh+CwAUcRxvBXBbKZ/kV+fm5vadBfkvayGA9SRPO9CPSf3ft5Bc"
        "d7rxZnYJAEh6A8l1ksrva8thZ7h/evlvdM4typf0+rMk/+WAVcGSBADmFxIAV/b7gzb90GY3yF1z2wACkuXttn1fDqDpmXA223xVPsk2XqUWStoj"
        "qUGyA+B8ANeWYEk6BuDXAGRmAYAnPDh3m9nDADqepfOSLiH53opqB5ImKzftKs+gN1+Ot3JPfq75B68gP6i8Oz/fzhiwNE0/Wf5pNBprgyC41gsO"
        "SB5O03RH96Qsy+7s/hbH8V/8a4dkTdLD9Xp9V5ZlkNQZRO17gNUNTNHV36/Jjy265pWac0Y2LCw3FwTBaJ/+cqFyI4H/FgKYj6LoNyQ3SuoAqEk6"
        "XhTF9WmanqwcYMlgJUmyDsBNktYDiCRNkTwk6Z4sy/7r1+8JWLPZvME5t9WbgCecc9+enZ19+kxBC71albdZ9LipTo9FCj8nj6Loa86590tqeyBb"
        "AG5stVrP+s3mywEriqJbJe0iWV/scA4ArgHw6TiOb07T9EAPEwNJn3fOrak4oI1mdt3w8PCGU6dOHa6cF8uh/XLducVxvNU5d7sHSyQdgL1pmv6+"
        "hwoNLDdJknc75/Z4ts6XTkcLrQ1gFYB99Xr9sl7nILmmYgIKSS2SK4ui+NJpwqdXDbDSM77Wv9YA1LXgKm9KkuS+JEnOX+4tmtnOCsPrAJ4xsx8B"
        "yPxa8yQj59y2rnOUWtAysx9LesRfQuj3tsHPL/qBJoB/HkOosQWHoc0ItPnFWHO5gBUAXJZlY2Z2B4CTAB7wfaMA3mdm93bHS4PKJbnCzGYAzAE4"
        "ZWZbsiy7WdJOzxx5Rl/eBVTh++/Msuwjkj4AYKb0lpJGh4aGRvoSYAyOgN41jg7HFzwz96PgfhRjCwD2NZoDEQEAsyz7XLPZ3JPn+USSJN8EsNOr"
        "wKZms7kxz/ODzhufQeU2Go2rwjAsJicnM7/Hlg9zHvHxXjV06BU0/wtAkOf5VBzHxwGcU6q8mYX9mMVx2KNbRkYvSoodJmwCMESH59qF/WT1eHpA"
        "AMMzcBaLLc/zCQAsiuI+59zOhT1TAK4EcFASlxBW8MSJE9NRFF0Yx/EOAG8H8DpJAcnRATWjXnFMp11YY3Achx39+DkX19E5MNxwl+YdQAJChyuG"
        "wuCGI9uGdnPv7KeWC1inl7d1zs1VVJDOuQuWqJLOO5P3ANhHcqTMIpxzZTYxkHkdNJwhgC8DeHwMdR0pfjHUdJdOpponEUALQTIJrIx527HtybNL"
        "AawMLZIoim4h2QBAM3shz/OfVdS06hSiJcRhpfwGgO8BGJHU8myRpH/7MOXCQXPMgfR/MwKOo7h1e3zVcMOtn8rVcUS9IsVJsNmWDODtSwas0Wic"
        "55zbXbEXRwH8EkBHUq2qepVckj2YFHaptvOVh8sArPXg173hvz5N04NJkmyQdH+ZiZzGeYSVNKp/u3xhbwSvCNj7Ykm4eQGOWL0UYywAaDab02Z2"
        "TFJHUptkM47jc71KXuwBM8+KqV4MI5l6tc79b8cn0AXJ8yp5HwE8nabp7wCkRVFkgzBW0giAzooVK+jfFwlF0vrUr7Rk4z0Iy6anp6ejKDrmg8fC"
        "q85dURT9VtJnKmyhc+7xbmb5SPy6OI5fIyn0B5CkUNJTRVE86JyrJsxvSpJkU7vdfp7kF30A20/lAi//E1EUTed5fiXJlZVwZXbVqlUzc3NzL854"
        "cgH8UHqgY709kwSrB8C84UjYJ1ywHumQKqnUXSR3+QKikbya5NXeKLcB1MzsaK1W+4O/8cID440o3+af7vrZcyR/7tkW+n2MSLo/DMN5kmVwjEoF"
        "A12VCCO5iuS3Kk7CSAZm9tjExEReLSy6/Sg0Bocn5/509Nzk0OrEbZjM1IYQEIAIOYJDNbrjmcZdn3JKzbOh2Sdg/Y6Z3UuyVjLBJ97w32ZJbpmZ"
        "mZnygAVVuaXn635IMk3TFwB836dZQQWUupkd96CXcpqVMKIqv10BSz7F6kj6Rrc9LUdxP4rQ7IMnW/r7aIO1uEbXCOGGagyaId3/cvvKmr2ze1/C"
        "sKIoTjrn/lGpIT3a5cEWI+osyz7sSzofBfBmALGvn/1V0tezLPubP0AbwPOS/vkKJW3zKnMYANM0/Wwcx0cB3ALgIknTAH7lnPupme0qL5bkY2Wg"
        "6uW3/YXtAfBWADcCiAE8JWksz/NDpXN5iZ0Zhy3cV/afh7bhnWsxvF3SNSBGrKNnWqa7L/jB3B81Bvd/uOq3Djjb1wEAAAAASUVORK5CYII="
    ),
}
# --- END GENERATED


if __name__ == "__main__":
    sys.exit(main())
