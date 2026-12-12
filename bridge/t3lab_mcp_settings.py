"""T3Lab MCP Settings: connect AI apps to a T3Lab MCP and choose what they may do there.

    python -I t3lab_mcp_settings.py [--host=Revit] [--tab=settings] the window (or: python -I bridge.py settings)
    python -I t3lab_mcp_settings.py --host=Revit --dump          the settings as JSON
    python -I t3lab_mcp_settings.py --host=Revit --set tier=read deny=a,b queue_wait_s=60 audit=off paused=on autostart=off theme=paper

Same file in T3Lab Revit / CAD / SketchUp / Archicad / Tekla MCP (docs/agent-cursors-ui.md): a short version of T3Lab Lite's
MCP Control, for one app: --host, else the app of the folder this file is in (%APPDATA%/T3LabCAD -> AutoCAD, a
checkout -> its bridge). Two tabs:
    Connect    add the app to every AI app found (the bridge's connect = register_mcp.py), check, remove, or copy the config
    Settings   what AI apps may do (tier), blocked tools, the longest wait for a turn, the audit log, pause, start with the app,
               and the look of this window and the Agent Bar (theme)
Saved in %APPDATA%/<data folder>/settings.json. Every bridge of that app reads it before its next call; a --flag or a
T3LAB<APP>_* variable in one AI app's config still wins for that app. Pause and start-with-the-app are the files the app
already reads: <data folder>/paused (Archicad, Tekla; the other apps pause from their Agent Cursors bar) and
<data folder>/autostart.off (Revit, AutoCAD). No MCP tool changes these settings: they are the user's.
Theme (T3 Lattice, the colours of T3Lab Harness): auto follows the app's own light / dark theme, which the add-in writes to
<data folder>/host_theme while the app runs (Revit 2024+, AutoCAD; SketchUp on Windows is light); when no app says, Night.
night / paper pick one by hand.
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
DEFAULTS = {"tier": "trusted", "deny": [], "queue_wait_s": 45, "audit": True, "theme": "auto"}
THEMES = ("auto", "night", "paper")
KEYS = "tier, deny, queue_wait_s, audit, paused, autostart, theme"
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
        elif key == "theme":
            value = str(value).strip().lower()
            if value not in THEMES:
                raise ValueError("theme: auto, night or paper")
        else:
            raise ValueError("unknown setting {!r}: {}".format(key, KEYS))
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

# T3 Lattice (T3Lab Harness design/design-system/tokens.css): Paper and Night. Primary buttons are ink on paper / paper on night,
# the keyboard focus is cyan; orange is not an accent here (it marks external AI apps in the cursors and the logo's signal).
PAPER = dict(bg="#FFFFFF", canvas="#FAFAFA", card="#F5F5F5", line="#EBEBEB", line2="#D6D6D6", text="#0A0A0A", muted="#5F5F69",
             accent="#0A0A0A", accent_fg="#FFFFFF", accent_dark="#2E2E33", accent_soft="#F5F5F5", accent_off="#A1A1AA",
             focus="#0B8FAA", knob="#FFFFFF", ok="#2E9A41", ok_text="#1F6B2D", ok_soft="#E3F3E5", bad="#D93A2B",
             bad_text="#9F2A1F", bad_soft="#FBE5E2", console="#141416", console_text="#ECECEF", select="#34343A", hint="#8B8B95")
NIGHT = dict(bg="#141416", canvas="#0A0A0A", card="#1B1B1E", line="#222226", line2="#34343A", text="#ECECEF", muted="#A1A1AA",
             accent="#F4F4F5", accent_fg="#0A0A0A", accent_dark="#D4D4D8", accent_soft="#242428", accent_off="#52525B",
             focus="#3FD0E8", knob="#141416", ok="#5ACB6A", ok_text="#5ACB6A", ok_soft="#16301B", bad="#F0503F",
             bad_text="#F0503F", bad_soft="#3A1714", console="#0A0A0A", console_text="#ECECEF", select="#34343A", hint="#8B8B95")
PALETTES = {"paper": PAPER, "night": NIGHT}
# T3Lab logo (t3lab-revit-api lib/GUI/T3Lab_logo.png), PNG base64 by height in px: 100 / 125 / 150 % screens
LOGO = {
    32: (
        "iVBORw0KGgoAAAANSUhEUgAAACcAAAAgCAYAAACRpmGNAAACsElEQVR42s2YvWsUURTFf/OhyRrMBvEDRIiVhYUgEoMKKSRgGjWKiBZWSaX/hNYWNiISxEpE"
        "Wy1TCNooFmolYqeCYiwWdd2w2ZmxOQ8uw+wwszML8+Ays/DmzrnnvnvunfWADWCK5qwYCIBLAP+ApGH2CZj0hbQpa6DrA2AT4G9D2IplPeAAgN8g1iLAA54B"
        "34AgFJWDER36JvKyKxAY6wvgnt3UhJQOlNIPAukBhMBDYKIEU54qvA8cAX7onBRdnsCcAfYZ1j3grkCGFbLJHuA28HHEczsF/DKsJcBXoCWQns19OMQCYLtx"
        "ekhnYlMOO8Au7d2W48f5mlAwt/T8liwBbuodYZkUAMwCd4DfqXPyE2in9ub58sTOl9RZ6zr5KJoJd75uiKHERBvpfqMEOMfIVQPMsfbIZLFwqQM8l4OeokzM"
        "tQw4X6l/recHCrIPzOv5gAxtyVt/BCQsACAPWAzsBo4aP74E963eEZUF51cAlZ40vgPrqZY1C5wclbm6lgtwzRRHLAyrWV3GHxMIP8MckHVVq21fy9LOyGZp"
        "HODshJFlPbGHqdo2cDldseEY0rZTwpxknFXH4BvJSGjmyRUJfFRGSp4YfUtypMQF+lTy4PpvlvWMVibm/oR9d51pHYixJelZS9csm0y927G3Os6COA1Mm2ae"
        "Z1lZWgZmXGHUDe5CagTKs/R5jcT8OQfYr7EQpoHFLDEtuVZcqusA53wsAHt1fkbpKIFYPwUcrgucA3LeVHKVj5wAuFZXQfQ1kC6Z7lA1C1eAHVXBBRoUj2tY"
        "jGsAFwMHgbN+gXRFQ1JlBfliSq/qaIHXi0T5ykTkZGJL4N/p92KFQhj2LbxQZLpoAS8zRLQDHNPex6m2Vod9LlqJbeC+vlE7GnvmzJ79wAtNzV311VGsq/9u"
        "3gNz/wE6fVRUlHGqlgAAAABJRU5ErkJggg=="
    ),
    40: (
        "iVBORw0KGgoAAAANSUhEUgAAADAAAAAoCAYAAAC4h3lxAAADP0lEQVR42tWZz4tNYRjHP+fc42c0MhZDyiywoITSJCU/MxQzJESUkbKxpOQPsGIrDRILC1ZK"
        "s5PM1KQsRJGlBY2mhKExc8+512KeR4+3c+/ce+55x5y33t7Ovec+5/k+7/d9nu95bgB8BhYDVSCgOCMBdgCMifNFmRVZh4AglA+QD4sSeYCb6vN3B1kRov9F"
        "aE9IsYZG/7FQPyoagJLsQr/SPixY9ANgEHgt7EkiIJbZahoNZFZyinQtX27JGgKVoCDZpyIOjwBrgJ8CsBoB14D5GXegJFv7A1gGrJPtbWXEwClghfFJAfSL"
        "88qc3MZO4AVwPwdbbcA3cdrOMaDD0AcESdRkxKvApESmF7gCbJHvR8VeyaS8RkcElIGrAiI2kY4kdY5ktP33kOrYCzwzBea3GH1kgGZJAIuAT2IzMWtFghRk"
        "sP2P89uBAeN4IrMs11kBKAvOiJ3YWYdc6jQz9EfXHcdjc90qAH3GS4m2C+CEAzST8UExNpGiUVoBoPduS6FOFfgILDA0S3WukfErY3Qbped5I9gw611g3CSQ"
        "zAB8y443NaK8qp7cnw1aSFPiAymIGmnd6eOS/5M0f2cDAHV2FHjiCLcYWAgcq+XvbFOjdxy/lE5nVX3+LwAlU/XTZgDMAYaBD6o0jf7fCHQ51JpRAImR7bVm"
        "WVL0DScL6XquXgX0PfYD7dMoXlWdbbJGTto+DFwGvqqU9g1AadABPG3hZSmQHVwKHAFuC6jYN4VCefhuuZ5okEr1lGafQyuvAFRm9BgqTHeYoxqVXmtDF7DB"
        "vOB4A6Db3gbsakUGO4kglMKGbwAlI7/bTWFqlZIAJ4F5atN3Gu0xVMorKXQCezRQvgCURQLvk8jn9RxtLfZpYHwBqMiBW2kPXI79om7pWiQ+KXTITXk5JQcV"
        "eEd9HuK5wAFPqVqTwWkgDD1ln03AWuGpj2dUgc3A1jDDAapXuJQuB00t8NlqvNAIAL3nPbWbtyrS3sp1d0ovycdO9zZTQNabXYhNxGPT3OqUe9+ltF7y/qcm"
        "aaa+hKZzkObUuCnxAJeYmb+c7jWqT/RN6JW8NS0Hlkir5bkAGzB5elgK2WrTN5rMaU4w1aF+CFz8A1XFlYWHW/d2AAAAAElFTkSuQmCC"
    ),
    48: (
        "iVBORw0KGgoAAAANSUhEUgAAADoAAAAwCAYAAABAIGlOAAAD5klEQVR42t2ZO2gUURSGv7k7SQyKaGwUVIIWKoLY+EAFUeMLn4WCL6JRtLYSbAQrG219RsRn"
        "o4KFaCMoKiqKjXZWCUZQUGIgKEl2Ziw8Rw7DZM1uZmaTuXCZ3WR27v3v+e9//nPHA7qBKUAEeBSnKZ6fwDJfQE6meE2BPgS++kBZ/li0iIZACTgP4As4BVgU"
        "oIGA/AC8BjxHsdtljawr6N4sAf3APaVxEYEGcr0PfBPQhQTqJKrn438sWjQd8A54K58DVd2ySTFpqq6qeZgBIH8EIqSBDHUyUYFECKAXmCuO6B8+HzgOTEhp"
        "sJJQpQ+YASwHnqUUVZ30ROAE0JRAWx+4JCCVrZm2bcAb4EkGz94iC2cdXSi9XxbYS9IffxS9CWiQ5zQA7cBHM4EXcl/jKMfRZzQA7+XZFuiQXK8bZqVGUStc"
        "uySCOvCAUOl5SuquE18hzw/MWPo9BJbKvEpp02gr8NIMWJZBdbXTBnonFkEdM5R5pJYylfsbgKcJAKMYrdIAqr+dDfwy+zE+1p4Rpp4R565TMcrEaZQ2UB33"
        "dEI0dexuoDlWiTFaZ9Rq9qHL2F15AqYZOJwwZ01bV4HfQvEoLaADWW34YfZmBOwDZhqLZ6uUXqDzfy7M1bjKebdJMfdjj0r6gO+GzqkBrUfJdUsA+QaMGvZW"
        "Uf+KLBvrQJWeP4AHMfC2HTEOaVwCta0zYc5ae64D5ghQN16BBkLLV2IvnYmcqnKT2E/GM1BV3xC4FksrFsMB8cPBWANaqsLQe3K9K/kyLkqh1KBtw5l6V2dK"
        "lkfYh+TaA9xMECW1hEeHSzF+HQBqBDqA1ZUEJOF3gUQuHiStpjYCs4DPsb1ck+e8mOA5q/G6SsOuCr+vpet8TiYF0dVhX0bAYln5oSroWzYlWSW9OSggg3oC"
        "9cxRizPRraa7/2yJebIlIitKrg4C5AnQLHyzRntvPVVXXcwCYFF8xVPcGgA7+fveVxc2d6B6ilcaLrGnVL9OE7D/wOcJVGm1Padyr8OO63IUoVBKqiUZbxtV"
        "9pXAQnJ+P6oJfZMY8HLGEdU33gd1oV2OtI2AHTnR1hn1bQaCvICWgenAqpzUXu3iTGB93nu0Tc5+gpzOndQaHgKivIBGIvcVD7Ay0oUNQKurcdLV3jsVWEN+"
        "x6Q2p04EOmoB2lUFbXrk+1qgJUfaxt1YezVANeE/MJ+jCkA9OREAmG+UN+8iwpP8XZOXPGdqQH1lF8rnQfnfIyN2uj8Hzb1Zd1sXf6llhZwAvlKhCH4splrv"
        "b+TvK/6oTn2/VyMdlJ67gWNSjfjAJ+AGcCHh3hbgLLBZkniWxiEykTwD3P4D7BePBdinhesAAAAASUVORK5CYII="
    ),
}
# The same logo in Night text colour (#ECECEF), for the Night theme
LOGO_NIGHT = {
    32: (
        "iVBORw0KGgoAAAANSUhEUgAAACcAAAAgCAYAAACRpmGNAAAC0ElEQVR42s2XPWgUURSFv3kzxo0hPyT+IChapVAQBBFRSCEBU/iTiIiNhW5stNDKgL2FtWKhUbAQ"
        "S8E2WKUQsRDEStIogoILQUWzbGZ2bM6TxzC7szszC/Pg8WZ2Z94799x77r3jNRrrP4ARqjPagA9cCARsmGqNT8BrI6RVGaHWZaBpKgQsljubwAuAKoGLAA94BXwF"
        "/EBUhjk3NLI4zvGuLzDuXgAP7Q8BMF4R1gzwAVgV6CgAngJb+2DKA/4CLeAQ8B3Y6AOIJ0+dAnY5rHvAAwk0AEKv0VjPY+kO4DZwGjiYQ/EjwGdgSqz5irNpCQIg"
        "DlJ8n6aglu6ngVvAVbH9E5gAfmmPOEONAbApw6YSsf5EHrA6IBDybi6IgH0CVQdGnThpaQ17AOfp+RpwxfnNKEyWnQrxXxBZSrwB3HWEE+q/box3UmcIzAN7ZVSs"
        "PV7a9OGSZTIsjYE5AWs6rvFyxGkb2ALcdBg2cvP9tD17ScK/C4Ky57SB7cBhZx8jxt7pjKhfcKYAqGSn8Q1YcRJ3W/F8XGf4/YIra1gDH+naEzgDLKaJyQwIhEmZ"
        "FsgK8CUhqHnlzsj10iDAWXd1mhtizz4bSnAXHVVnppK8bhsFJp00kSaMt1Jp4OS1uop+NAhwRiw8BhZ0HXQp9L4jgrZUfAx4Y/NdmW4Nxdic8tmw1rRZS4SUZW9x"
        "kII4CYwJaJwxk9XDCmPCCqNscAuJFqjbTKvhk8BZC9iUKIQxYDYtmfY56tbVpiQhAMwAOxU/eSqKL9ZPAAfKAmeBnHNyXJF23QculyWIFjAklXoF97TvXgK2FQXn"
        "A3+Ao8Aep0QVAdcG9gNnTA/uijq4yu0szie72BJK4PVerFx1LLJpYlPg3+t+toAQOnXgM6aHb8lnAjjkHD6kj5sl3X90uo+ySuFa1qehbdXHgXvK4DV1rne0esBu"
        "4DlwpGBzakNlDbj2DzkHv4u8kVxeAAAAAElFTkSuQmCC"
    ),
    40: (
        "iVBORw0KGgoAAAANSUhEUgAAADAAAAAoCAYAAAC4h3lxAAADYUlEQVR42tWYu2sUURTGf3tnfK3RQLQIImijhYVoQIMIwajBKGiiiIKiYkQULAQLQaxsTKWVKBIf"
        "BFsLH/gXiAja+EDETi0kmMWAGjTJzo6F54TDsLPZx9yQvXAZ5nXveX7nuydXKIx9A5YAMZCjeUYEbAtF+JYmElwN/QJ464CSedEslge4BcSO5hoxEALfgScAzaaA"
        "Wv8h8AsIm02BQEJ+SD3imsz6OeA58EaiJwqBosxGYTQns5SRpdNkuS1XB5RCoC1jS/nwakmUGgGe2nwIgUFgYZ0eCGShn8ByYJ24t5FRBI4CK4xMJTHMEPBb5C4C"
        "5AqFsSws1A1cAT4DxxtcqxX4AixNPB8H1ogXputXKLMWi8fApFimH7gEbJL3o7JeYCCv2hECU8BlUaJoLB0KdI4k1552RZVJqt/2iODdcj8BzBOrKCBENQJABCyW"
        "8LG55GS9m+VCPKxhgxjoEsF7TXKpZ1yDqFMEDkjsR8bSgfCe1wqdtSqg8XYNuGAEj2VxMoBO/f9cCie7kZClLsjbLNdJ+S/IuLpulT1i8ywAvgKPTZjVjdnjZsMs"
        "h8b1aRG+lPDKPeCPAZC6FfBNO96Zam7Hqkp0fy5wIQ2LB1IQg0R+HQba5Ts3FxVQYUeV4xviVgTywKE0eecaG72bkEvD6WQ5CJ1NBQJT9cvNnBTCl8AnA5eKRhuA"
        "zkRozaoCkaHtaXNKKvr1BArp9VQa/5iNsRtYNgPjVdbZKtcwAdv7gYvAD8MMvCqgYdAOPGvgsKQFrE2oxh1DPbyGkJPNdxjCV00oVSKBA0nq4jzDYwz0mVCYKZnD"
        "lEqvtaETWG8OON4UULe3AtvlPsgACJwUNnwroMJ2SfJGNN53VVmPAAt0Td8w2mdCKStQWA3sVEP5UmAKWATsEstntY+eQwbUML4UKEnCrbQJl2G/qFdPbj5DaF9G"
        "p7Vy5/I8cNBnEs8H9niCagWDY4BzntBnI7BW4tTHHjHQAWxxdSRQpcKl4bI37QybYY454Gw1Cug3H0lv3ipJey/3vQl3+6oz/a5KbRESFQtvj4zgkTybAIbleT7j"
        "5E3zdourwV0fgDOm2YShCH+BE/zvjQLcz7j1Ui6RHTBcS3NXO2U9wss7RLlXwFXpntnWx6Aolc84lLQ3+wg4/w95vuozS1s4YQAAAABJRU5ErkJggg=="
    ),
    48: (
        "iVBORw0KGgoAAAANSUhEUgAAADoAAAAwCAYAAABAIGlOAAAEDUlEQVR42t2ZS4gUVxSGv6quRAdDMLpR8DEoopIgQQiKCr4m0aBGF7owDJqJSVZZZKGiiIjZZOPC"
        "hW8UIdGVCmoExZWLoKA7xUWyMsYntIwDQTHTXeXmHHO8VPdMd1fdcurCpaqr63H/8/jP4wbVav/fwFggAQLKMxTPc2BeJCA/pHxDgV4CnkRATS6WTaMxUAEOAUQC"
        "TgGWBWhdQN4GbgBBSLnHMdVsWFLfrAD/AmfVjMsItC7Hc8BTAV1KoKFo9ZB7sWzaDIFbwE05ryvr1kyIyZJ1lc3jHABFwyAhVWQMEFSr/UmJSAigH5guGVGg1yPg"
        "J2B0Rh+riKkMABOB+cC1jLSqix4DbAdGpZhtBBwVkGqtqEbzkO4aYJdQfE/G714F/G4yH6vNF8AM4InrNtEw7H0oDcbAIPAesBHYBnwi//8h7w8z0Kqy6c8pXKLa"
        "PAc8Npb1llPXOgCoz64HtgLz5Pd/8u5E7ukUaEXeuQCY62jTCuFgI0JtV5sqrdXADmChuR7IIvIIXT+ahD10Qsp1N6R0AlRDRg+wE1iSApC0D3VosnVgCrDOpHju"
        "ug64IaVdoGrmu4G9RrKkfDjrTCcGtgBdsobIKcXuAxcEcL3RS1od3SLVV/J8ntmVLrwL+DZlzSroE8BLAZ1kBfSVY6Z5Dl3418Ak44+2SukHjg+VhYVtStn3+MCJ"
        "l7ZVMgBUTZckM6BFlFynBFBkwChJdQv7N7Wydx2omucz4HwTRt8i98YjFagdx1PWrInCcmCaE19HHFCN0deBO06cVFYeBWxqhmmkaFRTzpNOWLEYeoH3s4yjWS4+"
        "GuYM5HhG4qVLSrHUoD2NEpiwYJOsDXMOyvEB8FsKKcUC/PtGISYqAKBqoA9Y3IxAGuS801OUVBGtrwAmA/+4OW8RQBP57h5gaocCs0lMTVLFXuAXF2hYgF8mwKci"
        "+cEWzFdnPATwzSLIepE+GphWS2hIppUZDuESM8Ul3irnwgIIKBCgeeTNqu2NRbKuZjGzgTkNCugsXAMp0McawXoHql28SsZdCLd+HS9g34D3CVTN6itP5V6f/W7o"
        "kYRiKak+y9ltlNkXAh/jeX9UA/pKScBrOWtUd7w3q6BDj2abAGs9mW1o2LcLqPsCWgMmAIs8sb2mi5OAz337aI/0fuqe+k7aQ/oGSHwBTfi/+Zx45oUvgO6wzUW3"
        "eu9HwFL8tUltTB0D9LUD9F4LZvNAfi8Dxnk0Wzcb29QKUA3458150gRoIB0BgFmGeX0XEUGrpqv7HH8C+00pFBsN2r3Sy8BFefauka6vabsQj1rd8Q7MPAJ81+C+"
        "KxLDBkwpdlXKpyJGbztb+4Exzw3AD1KNRMBfwK/A4ZR7xwH7gC8liOeZOKhWH0q34fRrbbs8vcZKagcAAAAASUVORK5CYII="
    ),
}
AI_APPS = "Claude Desktop, Claude Code, Codex, Cursor, VS Code, Gemini CLI, Windsurf and Antigravity"


def run(host, tab="connect"):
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
    root.title("T3Lab {} MCP Settings".format(host))
    root.configure(bg=P["canvas"])
    families = set(tkfont.families(root))
    ui = next((f for f in ("Segoe UI", "Inter", "Helvetica Neue", "DejaVu Sans") if f in families), "TkDefaultFont")
    mono = next((f for f in ("Cascadia Mono", "Consolas", "DejaVu Sans Mono") if f in families), "TkFixedFont")
    F = dict(title=(ui, 13, "bold"), head=(ui, 10, "bold"), body=(ui, 10), small=(ui, 9), mono=(mono, 9))
    px = root.winfo_fpixels("1i") / 96.0          # 1.0 at 100 %, 1.25 at 125 %
    R = int(round(6 * px))                        # corner radius
    wrap = int(480 * px)
    state = {"busy": False, "tab": None}

    # -- rounded shapes (Tk frames are square: a canvas draws the shape, a frame inside holds the widgets)
    def round_rect(c, w, h, r, fill, outline):
        c.delete("shape")
        if w < 2 or h < 2:
            return
        r = min(r, (w - 1) // 2, (h - 1) // 2)
        x1, y1, x2, y2 = 0, 0, w - 1, h - 1
        pts = (x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r,
               x1, y1 + r, x1, y1)
        c.create_polygon(pts, smooth=True, fill=fill, outline=outline, tags="shape")
        c.tag_lower("shape")

    def rounded(parent, fill, outline, r=R, expand=False):
        """A rounded box; returns (canvas to pack, inner frame, recolour(fill, outline))."""
        pad = max(2, int(r * 0.35))
        c = tk.Canvas(parent, bg=parent["bg"], highlightthickness=0, bd=0)
        inner = tk.Frame(c, bg=fill)
        win = c.create_window(pad, pad, window=inner, anchor="nw")
        look = {"fill": fill, "outline": outline}

        def draw(e=None):
            w, hh = c.winfo_width(), c.winfo_height()
            round_rect(c, w, hh, r, look["fill"], look["outline"])
            c.itemconfigure(win, width=max(1, w - 2 * pad))
            if expand:
                c.itemconfigure(win, height=max(inner.winfo_reqheight(), hh - 2 * pad))

        def fit(e=None):
            c.configure(height=inner.winfo_reqheight() + 2 * pad, width=inner.winfo_reqwidth() + 2 * pad)
        c.bind("<Configure>", draw)
        inner.bind("<Configure>", fit)

        def recolour(fill_now, outline_now):
            look.update(fill=fill_now, outline=outline_now)
            inner.configure(bg=fill_now)
            draw()
        return c, inner, recolour

    # -- small widgets
    def label(parent, text="", font=None, fg=None, **kw):
        return tk.Label(parent, text=text, font=font or F["body"], fg=fg or P["text"], bg=parent["bg"], anchor="w", justify="left", **kw)

    def button(parent, text, command, kind="secondary"):
        base, fg, hover, border = {"primary": (P["accent"], P["accent_fg"], P["accent_dark"], P["accent"]),
                                   "secondary": (P["bg"], P["text"], P["card"], P["line2"]),
                                   "danger": (P["bg"], P["bad"], P["bad_soft"], P["line2"])}[kind]
        font = F["head"] if kind == "primary" else F["body"]
        c = tk.Canvas(parent, bg=parent["bg"], highlightthickness=0, bd=0, cursor="hand2")
        look = {"on": True, "fill": base, "text": text}

        def draw(e=None):
            f = tkfont.Font(root, font=font)
            w, hh = f.measure(look["text"]) + int(28 * px), f.metrics("linespace") + int(12 * px)
            c.configure(width=w, height=hh)
            round_rect(c, w, hh, R, look["fill"], border if kind != "primary" else look["fill"])
            c.delete("label")
            c.create_text(w // 2, hh // 2, text=look["text"], font=font, tags="label",
                          fill=fg if look["on"] or kind == "primary" else P["line2"])

        def enabled(on):
            look["on"] = on
            look["fill"] = base if on or kind != "primary" else P["accent_off"]
            c.configure(cursor="hand2" if on else "arrow")
            draw()

        def set_text(t):
            look["text"] = t
            draw()

        def paint(fill):
            if look["on"]:
                look["fill"] = fill
                draw()
        c.enabled, c.set_text = enabled, set_text
        c.bind("<Enter>", lambda e: paint(hover))
        c.bind("<Leave>", lambda e: paint(base))
        c.bind("<ButtonRelease-1>", lambda e: look["on"] and command())
        draw()
        return c

    def switch(parent, var):
        c = tk.Canvas(parent, width=40, height=22, bg=parent["bg"], highlightthickness=0, cursor="hand2")

        def draw(*_):
            c.delete("all")
            col = P["accent"] if var.get() else P["line2"]
            c.create_oval(1, 1, 21, 21, fill=col, outline=col)
            c.create_oval(19, 1, 39, 21, fill=col, outline=col)
            c.create_rectangle(11, 1, 29, 21, fill=col, outline=col)
            x = 29 if var.get() else 11
            c.create_oval(x - 8, 3, x + 8, 19, fill=P["knob"] if var.get() else P["bg"], outline=P["knob"] if var.get() else P["bg"])
        c.bind("<Button-1>", lambda e: var.set(not var.get()))
        var.trace_add("write", draw)
        draw()
        return c

    def card(parent, title, sub=None, expand=False):
        outer, box, _ = rounded(parent, P["bg"], P["line"], expand=expand)
        inner = tk.Frame(box, bg=P["bg"])
        inner.pack(fill="both", expand=True, padx=12, pady=(8, 10))
        top = tk.Frame(inner, bg=P["bg"])
        top.pack(fill="x")
        label(top, title, F["head"]).pack(side="left")
        if sub:
            label(inner, sub, F["small"], P["muted"], wraplength=wrap).pack(fill="x")
        return outer, inner, top

    def row(parent, title, sub, first=False):
        if not first:
            tk.Frame(parent, bg=P["line"], height=1).pack(fill="x")
        r = tk.Frame(parent, bg=P["bg"])
        r.pack(fill="x", pady=5)
        text = tk.Frame(r, bg=P["bg"])
        text.pack(side="left", fill="x", expand=True)
        label(text, title).pack(fill="x")
        label(text, sub, F["small"], P["muted"]).pack(fill="x")
        return r

    def boxed(parent, make):
        """An entry / spinbox in a rounded border that turns the focus colour (cyan) while typing."""
        outer, box, recolour = rounded(parent, P["bg"], P["line2"])
        w = make(box)
        w.pack(fill="x", padx=4, pady=2)
        w.bind("<FocusIn>", lambda e: recolour(P["bg"], P["focus"]), add="+")
        w.bind("<FocusOut>", lambda e: recolour(P["bg"], P["line2"]), add="+")
        return outer

    flat = dict(font=F["body"], relief="flat", bd=0, bg=P["bg"], fg=P["text"], insertbackground=P["text"], highlightthickness=0)

    # -- header: logo, name, bridge state
    bridge = bridge_path(host)
    header = tk.Frame(root, bg=P["bg"])
    header.pack(fill="x")
    head = tk.Frame(header, bg=P["bg"])
    head.pack(fill="x", padx=16, pady=(12, 4))
    size = min(LOGO, key=lambda s: abs(s - 32 * px))
    try:
        logos = LOGO_NIGHT if theme == "night" else LOGO
        mark = tk.PhotoImage(data="".join(logos[size]))
        root.iconphoto(True, tk.PhotoImage(data="".join(LOGO[32])))
        tk.Label(head, image=mark, bg=P["bg"]).pack(side="left")
        root._t3_logo = mark            # keep a reference: Tk drops an image Python no longer holds
    except tk.TclError:                 # a Tk without PNG (before 8.6): the name alone
        pass
    names = tk.Frame(head, bg=P["bg"])
    names.pack(side="left", padx=(12, 0))
    label(names, "T3Lab {} MCP".format(host), F["title"]).pack(fill="x")
    label(names, "Settings for every AI app that uses it", F["small"], P["muted"]).pack(fill="x")
    pill_ok = bridge is not None
    pill, pill_in, _ = rounded(head, P["ok_soft"] if pill_ok else P["bad_soft"], P["ok_soft"] if pill_ok else P["bad_soft"],
                               r=int(11 * px))
    tk.Label(pill_in, text="●  " + ("Bridge installed" if pill_ok else "Bridge not installed"), font=F["small"],
             fg=P["ok_text"] if pill_ok else P["bad_text"], bg=pill_in["bg"], padx=6, pady=0).pack()
    pill.pack(side="right")

    tabbar = tk.Frame(header, bg=P["bg"])
    tabbar.pack(fill="x", padx=8)
    tk.Frame(root, bg=P["line"], height=1).pack(fill="x")

    # -- footer: copyright, status, Save
    footer = tk.Frame(root, bg=P["bg"])
    footer.pack(side="bottom", fill="x")
    tk.Frame(footer, bg=P["line"], height=1).pack(fill="x")
    foot = tk.Frame(footer, bg=P["bg"])
    foot.pack(fill="x", padx=16, pady=8)
    label(foot, "© Copyright by T3Lab", F["small"], P["muted"]).pack(side="left")
    status = label(foot, "", F["small"], P["muted"])
    status.pack(side="left", padx=(12, 0))

    body = tk.Frame(root, bg=P["canvas"])
    body.pack(fill="both", expand=True, padx=12, pady=10)
    pages = {"connect": tk.Frame(body, bg=P["canvas"]), "settings": tk.Frame(body, bg=P["canvas"])}

    # -- Connect
    page = pages["connect"]
    other, other_in, other_top = card(page, "Other AI apps", "Add this to the MCP config of an app that is not listed above.")
    other.pack(side="bottom", fill="x", pady=(8, 0))
    snip_box, snip_in, _ = rounded(other_in, P["card"], P["line"])
    snip_box.pack(fill="x", pady=(6, 0))
    snippet = tk.Text(snip_in, height=8, wrap="none", font=F["mono"], relief="flat", bd=0, bg=P["card"], fg=P["text"], padx=8, pady=4,
                      highlightthickness=0)
    snippet.pack(fill="x")
    snippet.insert("1.0", config_snippet(host))
    snippet.configure(state="disabled")

    def copy_snippet():
        root.clipboard_clear()
        root.clipboard_append(snippet.get("1.0", "end").strip())
        copy_btn.set_text("Copied")
        root.after(1500, lambda: copy_btn.set_text("Copy"))
    copy_btn = button(other_top, "Copy", copy_snippet)
    copy_btn.pack(side="right")

    apps, apps_in, _ = card(page, "Connect AI apps", "Adds the server '{}' to {}, whichever are on this PC. Their config files are "
                                                     "backed up first.".format(h["server"], AI_APPS), expand=True)
    apps.pack(fill="both", expand=True)
    actions = tk.Frame(apps_in, bg=P["bg"])
    actions.pack(fill="x", pady=(8, 8))
    label(apps_in, "Bridge: " + (bridge or "not installed - run install.ps1 (README)"), F["small"], P["muted"],
          wraplength=wrap).pack(side="bottom", fill="x", pady=(6, 0))
    con_box, con_in, _ = rounded(apps_in, P["console"], P["console"], expand=True)
    con_box.pack(fill="both", expand=True)
    out = tk.Text(con_in, height=4, wrap="word", font=F["mono"], relief="flat", bd=0, bg=P["console"], fg=P["console_text"], padx=8,
                  pady=4, highlightthickness=0, insertbackground=P["console_text"], selectbackground=P["select"])
    out.tag_configure("hint", foreground=P["hint"])
    out.pack(fill="both", expand=True)

    def write_out(text, clear=False, tag=None):
        out.configure(state="normal")
        if clear:
            out.delete("1.0", "end")
        out.insert("end", text, tag or ())
        out.see("end")
        out.configure(state="disabled")

    def run_connect(mode):
        if state["busy"]:
            return
        cmd = connect_command(host, mode)
        if cmd is None:
            write_out("The bridge of T3Lab {} MCP is not installed: run its install.ps1 first (README).\n".format(host), True)
            return
        state["busy"] = True
        for b in connect_buttons:
            b.enabled(False)
        write_out({"connect": "Connecting", "check": "Checking", "remove": "Removing"}[mode] + " every AI app found...\n", True, "hint")

        def work():
            try:
                flags = 0x08000000 if os.name == "nt" else 0   # CREATE_NO_WINDOW
                p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120, creationflags=flags)
                text = p.stdout.decode("utf-8", "replace")
                if mode == "connect" and p.returncode == 0:
                    text += "\nDone. Restart each AI app to load the server."
            except (OSError, subprocess.SubprocessError) as ex:
                text = "Could not run the bridge: {}".format(ex)

            def done():
                write_out(text)
                state["busy"] = False
                for b in connect_buttons:
                    b.enabled(True)
            root.after(0, done)
        threading.Thread(target=work, daemon=True).start()

    connect_buttons = [button(actions, "Connect all AI apps", lambda: run_connect("connect"), "primary"),
                       button(actions, "Check", lambda: run_connect("check")),
                       button(actions, "Remove", lambda: run_connect("remove"), "danger")]
    connect_buttons[0].pack(side="left")
    connect_buttons[1].pack(side="left", padx=(6, 0))
    connect_buttons[2].pack(side="right")
    write_out("Results show here.", True, "hint")

    # -- Settings
    page = pages["settings"]
    values = load(host)
    tier_var = tk.StringVar(value=values["tier"])
    deny_var = tk.StringVar(value=", ".join(values["deny"]))
    wait_var = tk.StringVar(value=str(values["queue_wait_s"]))
    audit_var = tk.BooleanVar(value=values["audit"])
    pause_var = tk.BooleanVar(value=values.get("paused", False))
    start_var = tk.BooleanVar(value=values.get("autostart", True))

    access, access_in, _ = card(page, "What AI apps may do")
    access.pack(fill="x")
    options = {}
    for t in TIERS:
        title, sub = TIER_TEXT[t].format(code=h["code"]).split(": ", 1)
        shape, box, recolour = rounded(access_in, P["bg"], P["line"])
        shape.configure(cursor="hand2")
        shape.pack(fill="x", pady=(6, 0))
        dot = tk.Canvas(box, width=18, height=18, bg=P["bg"], highlightthickness=0)
        dot.pack(side="left", padx=(8, 8))
        words = tk.Frame(box, bg=P["bg"])
        words.pack(side="left", fill="x", expand=True, pady=3)
        parts = [box, dot, words, label(words, title, F["head"]), label(words, sub[:1].upper() + sub[1:], F["small"], P["muted"])]
        parts[3].pack(fill="x")
        parts[4].pack(fill="x")
        for w in parts + [shape]:
            w.bind("<Button-1>", lambda e, t=t: tier_var.set(t))
        options[t] = (recolour, parts)

    def paint_tiers(*_):
        for t, (recolour, (box, dot, words, title, sub)) in options.items():
            on = tier_var.get() == t
            bg = P["accent_soft"] if on else P["bg"]
            recolour(bg, P["accent"] if on else P["line"])
            for w in (dot, words, title, sub):
                w.configure(bg=bg)
            dot.delete("all")
            dot.create_oval(2, 2, 16, 16, outline=P["accent"] if on else P["line2"], width=2, fill=P["bg"])
            if on:
                dot.create_oval(6, 6, 12, 12, fill=P["accent"], outline=P["accent"])
    tier_var.trace_add("write", paint_tiers)
    paint_tiers()

    limits, limits_in, _ = card(page, "Limits")
    limits.pack(fill="x", pady=(8, 0))
    r = row(limits_in, "Blocked tools", "Tool names, comma between them", first=True)
    boxed(r, lambda p: tk.Entry(p, textvariable=deny_var, width=26, **flat)).pack(side="right")
    r = row(limits_in, "Longest wait for a turn", "Seconds, {} to {}".format(WAIT_MIN, WAIT_MAX))
    label(r, "s", F["small"], P["muted"]).pack(side="right", padx=(6, 0))
    boxed(r, lambda p: tk.Spinbox(p, from_=WAIT_MIN, to=WAIT_MAX, increment=5, textvariable=wait_var, width=5, justify="right",
                                  buttonbackground=P["card"], **flat)).pack(side="right")
    switch(row(limits_in, "Audit log", "Keep a log of every call"), audit_var).pack(side="right")
    if h["pause"]:
        switch(row(limits_in, "Pause AI changes", "Reading still works"), pause_var).pack(side="right")
    if h["autostart"]:
        switch(row(limits_in, "Start with {}".format(host), "Start the MCP server when {} opens".format(host)),
               start_var).pack(side="right")
    theme_var = tk.StringVar(value=choice)
    r = row(limits_in, "Theme", "This window and the Agent Bar. Auto follows {}, else Night".format(host))
    seg = tk.Frame(r, bg=P["bg"])
    seg.pack(side="right", before=r.winfo_children()[0])   # before the words, so they wrap and the chips stay whole
    seg_parts = {}
    for key, text in (("auto", "Auto"), ("night", "Night"), ("paper", "Paper")):
        chip = tk.Label(seg, text=text, font=F["small"], padx=8, pady=2, cursor="hand2", bd=0)
        chip.pack(side="left", padx=(4, 0))
        chip.bind("<Button-1>", lambda e, k=key: theme_var.set(k))
        seg_parts[key] = chip

    def paint_theme(*_):
        for key, chip in seg_parts.items():
            on = theme_var.get() == key
            chip.configure(bg=P["accent"] if on else P["card"], fg=P["accent_fg"] if on else P["text"])
    theme_var.trace_add("write", paint_theme)
    paint_theme()
    label(page, "Each AI app applies these from its next call. An app whose own config sets --tier or --deny keeps that.{}".format(
        "" if h["pause"] else " Pause AI changes from the Agent Cursors bar in {}.".format(host)), F["small"], P["muted"],
        wraplength=wrap).pack(fill="x", pady=(6, 0))

    def save_now():
        changes = {"tier": tier_var.get(), "deny": deny_var.get(), "queue_wait_s": wait_var.get(), "audit": audit_var.get(),
                   "theme": theme_var.get()}
        if h["pause"]:
            changes["paused"] = pause_var.get()
        if h["autostart"]:
            changes["autostart"] = start_var.get()
        try:
            save(host, changes)
        except (ValueError, OSError) as ex:
            status.configure(text=str(ex), fg=P["bad"])
            return
        if resolve_theme(theme_var.get(), host_theme(host)) != theme:   # the new look: open the window again in it
            state["reopen"] = True
            root.destroy()
            return
        status.configure(text="✓  Saved", fg=P["ok"])
        root.after(3000, lambda: status.cget("fg") == P["ok"] and status.configure(text=""))
    save_btn = button(foot, "Save", save_now, "primary")

    # -- tabs
    tabs = {}

    def select(name):
        state["tab"] = name
        for key, (text, line) in tabs.items():
            on = key == name
            text.configure(fg=P["text"] if on else P["muted"])
            line.configure(bg=P["accent"] if on else P["bg"])
            pages[key].pack_forget()
        pages[name].pack(fill="both", expand=True)
        save_btn.pack_forget()
        if name == "settings":
            save_btn.pack(side="right")
        status.configure(text="")

    for key, text in (("connect", "Connect"), ("settings", "Settings")):
        t = tk.Frame(tabbar, bg=P["bg"], cursor="hand2")
        t.pack(side="left")
        word = tk.Label(t, text=text, font=F["head"], bg=P["bg"], padx=8, pady=5, cursor="hand2")
        word.pack()
        line = tk.Frame(t, height=2, bg=P["bg"])
        line.pack(fill="x")
        for w in (t, word):
            w.bind("<Button-1>", lambda e, k=key: select(k))
        tabs[key] = (word, line)

    # one size for both pages, so a tab switch does not resize the window
    width = int(560 * px)
    height = 0
    for key in pages:
        select(key)
        root.update_idletasks()
        height = max(height, root.winfo_reqheight())
    root.geometry("{}x{}".format(width, height))
    root.minsize(int(500 * px), height)
    select(tab if tab in pages else "connect")
    root.bind("<Control-s>", lambda e: state["tab"] == "settings" and save_now())
    root.mainloop()
    if state.get("reopen"):
        run(host, "settings")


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
    try:
        run(host, next((a.split("=", 1)[1] for a in argv if a.startswith("--tab=")), "connect"))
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
