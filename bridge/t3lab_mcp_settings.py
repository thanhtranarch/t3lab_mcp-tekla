"""T3Lab MCP Settings: connect AI apps to a T3Lab MCP and choose what they may do there.

    python -I t3lab_mcp_settings.py [--host=Revit]               the window (or: python -I bridge.py settings)
    python -I t3lab_mcp_settings.py --host=Revit --dump          the settings as JSON
    python -I t3lab_mcp_settings.py --host=Revit --set tier=read deny=a,b queue_wait_s=60 audit=off paused=on autostart=off

Same file in T3Lab Revit / CAD / SketchUp / Archicad / Tekla MCP (docs/agent-cursors-ui.md): a short version of T3Lab Lite's
MCP Control, for one app: --host, else the app of the folder this file is in (%APPDATA%/T3LabCAD -> AutoCAD, a
checkout -> its bridge). Two tabs:
    Connect    add the app to every AI app found (the bridge's connect = register_mcp.py), check, remove, or copy the config
    Settings   what AI apps may do (tier), blocked tools, the longest wait for a turn, the audit log, pause, start with the app
Saved in %APPDATA%/<data folder>/settings.json. Every bridge of that app reads it before its next call; a --flag or a
T3LAB<APP>_* variable in one AI app's config still wins for that app. Pause and start-with-the-app are the files the app
already reads: <data folder>/paused (Archicad, Tekla; the other apps pause from their Agent Cursors bar) and
<data folder>/autostart.off (Revit, AutoCAD). No MCP tool changes these settings: they are the user's.
Standard library only (tkinter for the window), Python 3.8+.
"""

import json
import os
import subprocess
import sys
import threading

APPDATA = os.environ.get("APPDATA") or os.path.expanduser("~")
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
DEFAULTS = {"tier": "experimental", "deny": [], "queue_wait_s": 45, "audit": True}
WAIT_MIN, WAIT_MAX = 5, 600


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
                value = int(float(value))
            except (TypeError, ValueError):
                raise ValueError("queue_wait_s: a number of seconds")
            if not WAIT_MIN <= value <= WAIT_MAX:
                raise ValueError("queue_wait_s: {} to {} seconds".format(WAIT_MIN, WAIT_MAX))
        elif key in ("audit", "paused", "autostart"):
            value = _bool(value)
        else:
            raise ValueError("unknown setting {!r}: tier, deny, queue_wait_s, audit, paused, autostart".format(key))
        out[key] = value
    return out


def load(host, appdata=None):
    """Saved settings over the defaults, plus the pause / start files the app reads."""
    values = dict(DEFAULTS)
    try:
        with open(settings_file(host, appdata), "r", encoding="utf-8") as f:
            saved = json.load(f)
        if isinstance(saved, dict):
            for key in DEFAULTS:
                if key in saved:
                    try:
                        values.update(clean({key: saved[key]}))
                    except ValueError:
                        pass   # a hand-edited bad value: the default
    except (OSError, ValueError):
        pass
    h = HOSTS[host]
    if h["pause"]:
        values["paused"] = os.path.exists(_flag(host, "paused", appdata))
    if h["autostart"]:
        values["autostart"] = not os.path.exists(_flag(host, "autostart.off", appdata))
    return values


def save(host, changes, appdata=None):
    """Write the changed settings; returns the settings as load() reads them back."""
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
        current = {k: v for k, v in load(host, appdata).items() if k in DEFAULTS}
        current.update(saved)
        path = settings_file(host, appdata)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(current, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    if "paused" in changes:
        _set_file(_flag(host, "paused", appdata), changes["paused"], "")
    if "autostart" in changes:
        _set_file(_flag(host, "autostart.off", appdata), not changes["autostart"],
                  "T3Lab {} MCP does not start with {} while this file exists.".format(host, host))
    return load(host, appdata)


def _set_file(path, present, text):
    if present and not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    elif not present and os.path.exists(path):
        os.remove(path)


def bridge_path(host, appdata=None):
    """The installed bridge (data folder), else one next to this file (a checkout)."""
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (os.path.join(data_dir(host, appdata), "bridge.py"), os.path.join(here, "bridge.py"),
              os.path.join(here, "t3lab_{}_bridge.py".format(HOSTS[host]["folder"][5:].lower()))):
        if os.path.isfile(p):
            return p
    return None


def python_path():
    """python.exe, not pythonw.exe: the AI apps read the bridge's stdout."""
    exe = sys.executable or "python"
    if exe.lower().endswith("pythonw.exe"):
        exe = exe[:-11] + "python.exe"
    return exe


def config_snippet(host, appdata=None):
    """The mcpServers entry for an AI app Connect does not know (most use this JSON)."""
    bridge = bridge_path(host, appdata) or os.path.join(data_dir(host, appdata), "bridge.py")
    return json.dumps({"mcpServers": {HOSTS[host]["server"]: {"command": python_path(), "args": ["-I", bridge]}}}, indent=2)


def connect_command(host, mode, appdata=None):
    """bridge.py connect [--check | --remove] for every AI app found."""
    bridge = bridge_path(host, appdata)
    if bridge is None:
        return None
    cmd = [python_path(), "-I", bridge, "connect"]
    if mode in ("check", "remove"):
        cmd.append("--" + mode)
    return cmd


# --------------------------------------------------------------------------- the window

LIGHT = dict(bg="#FFFFFF", card="#F3F4F6", line="#E5E7EB", text="#111827", muted="#6B7280", accent="#EA680C", ok="#16A34A",
             bad="#DC2626")


def run(host):
    import tkinter as tk
    from tkinter import ttk

    P = LIGHT
    root = tk.Tk()
    root.title("T3Lab {} MCP Settings".format(host))
    root.geometry("520x560")
    root.minsize(460, 500)
    root.configure(bg=P["bg"])
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    font, bold, small = ("Segoe UI", 9), ("Segoe UI", 9, "bold"), ("Segoe UI", 8)
    style.configure(".", background=P["bg"], foreground=P["text"], font=font)
    style.configure("TNotebook", background=P["bg"], borderwidth=0)
    style.configure("TNotebook.Tab", padding=(14, 4), background=P["card"])
    style.map("TNotebook.Tab", background=[("selected", P["bg"])])
    style.configure("Muted.TLabel", foreground=P["muted"], font=small)
    style.configure("Head.TLabel", font=bold)
    style.configure("Accent.TButton", foreground="#FFFFFF", background=P["accent"])
    style.map("Accent.TButton", background=[("active", "#C2410C")])

    state = {"host": host, "busy": False}
    header = ttk.Frame(root, padding=(12, 10, 12, 4))
    header.pack(fill="x")
    ttk.Label(header, text="●  T3Lab {} MCP Settings".format(host), style="Head.TLabel").pack(side="left")

    tabs = ttk.Notebook(root)
    tabs.pack(fill="both", expand=True, padx=12)
    connect_tab = ttk.Frame(tabs, padding=12)
    settings_tab = ttk.Frame(tabs, padding=12)
    tabs.add(connect_tab, text="Connect")
    tabs.add(settings_tab, text="Settings")

    # Connect
    where = ttk.Label(connect_tab, style="Muted.TLabel", wraplength=440, justify="left")
    where.pack(fill="x")
    row = ttk.Frame(connect_tab)
    row.pack(fill="x", pady=(8, 6))
    out = tk.Text(connect_tab, height=6, wrap="word", font=("Consolas", 9), relief="flat", bg=P["card"], fg=P["text"],
                  highlightthickness=0, padx=6, pady=4)
    snippet = tk.Text(connect_tab, height=10, wrap="none", font=("Consolas", 9), relief="flat", bg=P["card"], fg=P["text"],
                      highlightthickness=0, padx=6, pady=4)

    def write_out(text, clear=False):
        out.configure(state="normal")
        if clear:
            out.delete("1.0", "end")
        out.insert("end", text)
        out.see("end")
        out.configure(state="disabled")

    def run_connect(mode):
        if state["busy"]:
            return
        cmd = connect_command(state["host"], mode)
        if cmd is None:
            write_out("The bridge of T3Lab {} MCP is not installed: run its install.ps1 first (README).\n".format(state["host"]), True)
            return
        state["busy"] = True
        write_out({"connect": "Connecting", "check": "Checking", "remove": "Removing"}[mode] + " every AI app found...\n", True)

        def work():
            try:
                flags = 0x08000000 if os.name == "nt" else 0   # CREATE_NO_WINDOW
                p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120, creationflags=flags)
                text = p.stdout.decode("utf-8", "replace")
                if mode == "connect" and p.returncode == 0:
                    text += "\nDone. Restart each AI app to load the server."
            except (OSError, subprocess.SubprocessError) as ex:
                text = "Could not run the bridge: {}".format(ex)
            root.after(0, lambda: (write_out(text), state.update(busy=False)))
        threading.Thread(target=work, daemon=True).start()

    ttk.Button(row, text="Connect all AI apps", style="Accent.TButton", command=lambda: run_connect("connect")).pack(side="left")
    ttk.Button(row, text="Check", command=lambda: run_connect("check")).pack(side="left", padx=(6, 0))
    ttk.Button(row, text="Remove", command=lambda: run_connect("remove")).pack(side="left", padx=(6, 0))

    def copy_snippet():
        root.clipboard_clear()
        root.clipboard_append(snippet.get("1.0", "end").strip())
        copy_btn.configure(text="Copied")
        root.after(1500, lambda: copy_btn.configure(text="Copy"))

    snippet.pack(side="bottom", fill="x", pady=(4, 0))
    other = ttk.Frame(connect_tab)
    other.pack(side="bottom", fill="x", pady=(10, 0))
    ttk.Label(other, text="Other AI apps: add this to their MCP config", style="Muted.TLabel").pack(side="left")
    copy_btn = ttk.Button(other, text="Copy", command=copy_snippet)
    copy_btn.pack(side="right")
    out.pack(fill="both", expand=True)

    # Settings
    tier_var = tk.StringVar()
    deny_var = tk.StringVar()
    wait_var = tk.StringVar()
    audit_var = tk.BooleanVar()
    pause_var = tk.BooleanVar()
    start_var = tk.BooleanVar()
    ttk.Label(settings_tab, text="What AI apps may do", style="Head.TLabel").pack(anchor="w")
    tier_buttons = {t: ttk.Radiobutton(settings_tab, variable=tier_var, value=t) for t in TIERS}
    for b in tier_buttons.values():
        b.pack(anchor="w", pady=1)
    pause_box = ttk.Checkbutton(settings_tab, variable=pause_var)
    start_box = ttk.Checkbutton(settings_tab, variable=start_var)
    separator = ttk.Separator(settings_tab)
    separator.pack(fill="x", pady=8)
    grid = ttk.Frame(settings_tab)
    grid.pack(fill="x")
    ttk.Label(grid, text="Blocked tools").grid(row=0, column=0, sticky="w", pady=2)
    ttk.Entry(grid, textvariable=deny_var).grid(row=0, column=1, sticky="we", padx=(8, 0))
    ttk.Label(grid, text="tool names, comma between them", style="Muted.TLabel").grid(row=1, column=1, sticky="w", padx=(8, 0))
    ttk.Label(grid, text="Longest wait for a turn (s)").grid(row=2, column=0, sticky="w", pady=(6, 2))
    ttk.Spinbox(grid, from_=WAIT_MIN, to=WAIT_MAX, increment=5, textvariable=wait_var, width=8).grid(row=2, column=1, sticky="w",
                                                                                                      padx=(8, 0), pady=(6, 2))
    ttk.Checkbutton(grid, text="Keep an audit log of every call", variable=audit_var).grid(row=3, column=0, columnspan=2, sticky="w",
                                                                                         pady=(6, 0))
    grid.columnconfigure(1, weight=1)
    note = ttk.Label(settings_tab, style="Muted.TLabel", wraplength=440, justify="left")
    note.pack(fill="x", pady=(10, 0))
    save_row = ttk.Frame(settings_tab)
    save_row.pack(side="bottom", fill="x")

    foot = ttk.Frame(root, padding=(12, 6, 12, 10))
    foot.pack(fill="x")
    ttk.Label(foot, text="© Copyright by T3Lab", style="Muted.TLabel").pack(side="left")
    status = ttk.Label(foot, style="Muted.TLabel")
    status.pack(side="left", padx=(12, 0))

    def show(host_now):
        state["host"] = host_now
        h = HOSTS[host_now]
        values = load(host_now)
        bridge = bridge_path(host_now)
        where.configure(text="Adds the server '{}' to Claude Desktop, Claude Code, Codex, Cursor, VS Code, Gemini CLI, Windsurf and "
                             "Antigravity, whichever are on this PC (their config files are backed up first).\nBridge: {}".format(
                                 h["server"], bridge or "not installed - run install.ps1 (README)"))
        snippet.configure(state="normal")
        snippet.delete("1.0", "end")
        snippet.insert("1.0", config_snippet(host_now))
        snippet.configure(state="disabled")
        write_out("", True)
        for t, b in tier_buttons.items():
            b.configure(text=TIER_TEXT[t].format(code=h["code"]))
        tier_var.set(values["tier"])
        deny_var.set(", ".join(values["deny"]))
        wait_var.set(str(values["queue_wait_s"]))
        audit_var.set(values["audit"])
        pause_box.pack_forget()
        start_box.pack_forget()
        if h["pause"]:
            pause_var.set(values["paused"])
            pause_box.configure(text="Pause AI changes in {} (reading still works)".format(host_now))
            pause_box.pack(anchor="w", pady=(8, 0), before=separator)
        if h["autostart"]:
            start_var.set(values["autostart"])
            start_box.configure(text="Start the MCP server with {}".format(host_now))
            start_box.pack(anchor="w", pady=(2 if h["pause"] else 8, 0), before=separator)
        note.configure(text="Saved for every AI app that uses T3Lab {} MCP; each one applies it from its next call. An app whose "
                            "own config sets --tier or --deny keeps that.{}".format(
                                host_now, "" if h["pause"] else " Pause AI changes from the Agent Cursors bar in " + host_now + "."))
        status.configure(text="")

    def save_now():
        h = HOSTS[state["host"]]
        changes = {"tier": tier_var.get(), "deny": deny_var.get(), "queue_wait_s": wait_var.get(), "audit": audit_var.get()}
        if h["pause"]:
            changes["paused"] = pause_var.get()
        if h["autostart"]:
            changes["autostart"] = start_var.get()
        try:
            save(state["host"], changes)
        except (ValueError, OSError) as ex:
            status.configure(text=str(ex), foreground=P["bad"])
            return
        status.configure(text="Saved", foreground=P["ok"])

    ttk.Button(save_row, text="Save", style="Accent.TButton", command=save_now).pack(side="right")
    show(host)
    root.mainloop()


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
                    raise ValueError("--set takes key=value pairs: tier, deny, queue_wait_s, audit, paused, autostart")
                key, value = pair.split("=", 1)
                changes[key.strip().replace("-", "_")] = value
            if not changes:
                raise ValueError("--set needs key=value pairs")
            print(json.dumps(dict(save(host, changes), host=host), ensure_ascii=False, indent=2))
            return 0
        if "--dump" in argv:
            print(json.dumps(dict(load(host), host=host, file=settings_file(host)), ensure_ascii=False, indent=2))
            return 0
    except (ValueError, OSError) as ex:
        print(json.dumps({"error_code": "bad_arguments", "message": str(ex), "nothing_ran": True}, ensure_ascii=False))
        return 2
    try:
        run(host)
    except ImportError:   # the embeddable Python has no tkinter: the file in Notepad, the CLI for the rest
        path = settings_file(host)
        if not os.path.exists(path):
            save(host, dict(DEFAULTS))
        print("No tkinter in this Python: edit {} or use: bridge.py settings set tier=read ...".format(path))
        if os.name == "nt":
            os.startfile(path)  # noqa: S606 - the user's own settings file
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
