"""T3Lab MCP Update (the add-in's Update button, the Agent Bar's Update, bridge.py update): is there a newer release on GitHub,
and if the user says Yes, download it and install it for this user (no admin).

    python -I t3lab_update.py --host=Revit --check [--installed=1.1.0] [--lines] [--out=<file>]   what the button shows
    python -I t3lab_update.py --host=Revit --install --expect=1.2.0 [--plugins=<dir>] [--pause]   after the user's Yes
    python -I t3lab_update.py --host=Revit --reload                                              restart this app's MCP server
    python -I t3lab_update.py --host=Revit                                                       check, then ask in the terminal

Same file in T3Lab Revit / CAD / SketchUp / Archicad / Tekla MCP (docs/agent-cursors-ui.md); tests/test_update.py too.
Check: GET https://api.github.com/repos/thanhtranarch/<repo>/releases/latest (no token, CHECK_TIMEOUT s). Its tag vX.Y.Z
newer than the installed version -> state "update"; same or older, or no release yet (404) -> "latest"; no network ->
"offline"; anything else (rate limit, bad answer) -> "error". The button reloads the MCP server for every state but "update",
and for "update" asks first: "Update to X.Y.Z? (installed A.B.C)". Nothing is downloaded or run before that Yes; --install
needs --expect=<the version the user said Yes to> and refuses when the latest release is another one.
Install: only the assets named in HOSTS (the files release.yml publishes), from https URLs on DOWNLOAD_HOSTS (every redirect
is checked), each checked against the SHA-256 GitHub lists for it, saved under %TEMP%\\T3LabUpdate. Anything else: refused,
and the release page (github.com/thanhtranarch/<repo>/releases/...) is offered instead.
    Revit     T3LabRevitMCP.zip: its own install.ps1 -Source <zip> -Yes -NoClients (AI app configs are left as they are)
    Tekla     install.ps1 + T3LabTekla.zip: install.ps1 -Source <zip> -NoRegister (it stops the running agents first)
    AutoCAD   T3LabCAD.zip: T3LabCAD/* -> %APPDATA%\\T3LabCAD, T3LabCAD.bundle -> %APPDATA%\\Autodesk\\ApplicationPlugins
    SketchUp  T3LabSketchUp.zip: T3LabSketchUp/* -> %APPDATA%\\T3LabSketchUp, the .rbz into --plugins (SketchUp's Plugins folder),
              else into every SketchUp Plugins folder that already has t3lab_sketchup_mcp.rb
    Archicad  T3LabArchicad.zip: T3LabArchicad/* -> %APPDATA%\\T3LabArchicad
(the zip layouts of scripts/package.py, which T3Lab MCP Control installs the same way). A file in use (a loaded add-in DLL)
is renamed aside to <name>.t3lab-old<n> and replaced, so the app loads the new one at its next start; only a file that
cannot be renamed either is left and reported.
Standard library only, Python 3.8+.
"""

import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile

OWNER = "thanhtranarch"
APPDATA = os.environ.get("APPDATA") or os.path.expanduser("~")
API = "https://api.github.com/repos/{owner}/{repo}/releases/latest"
CHECK_TIMEOUT = 5.0
DOWNLOAD_TIMEOUT = 60.0
DOWNLOAD_HOSTS = ("github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")
USER_AGENT = "t3lab-mcp-update"
# app -> GitHub repo, data folder, the release assets the update uses (release.yml), how they are installed
HOSTS = {
    "Revit": dict(repo="t3lab_mcp-revit", folder="T3LabRevit", assets=("T3LabRevitMCP.zip",), kind="script"),
    "AutoCAD": dict(repo="t3lab_mcp-cad", folder="T3LabCAD", assets=("T3LabCAD.zip",), kind="files"),
    "SketchUp": dict(repo="t3lab_mcp-sketchup", folder="T3LabSketchUp", assets=("T3LabSketchUp.zip",), kind="files"),
    "Archicad": dict(repo="t3lab_mcp-archicad", folder="T3LabArchicad", assets=("T3LabArchicad.zip",), kind="files"),
    "Tekla": dict(repo="t3lab_mcp-tekla", folder="T3LabTekla", assets=("T3LabTekla.zip", "install.ps1"), kind="script"),
}
ALIASES = {"cad": "AutoCAD", "acad": "AutoCAD", "su": "SketchUp", "ac": "Archicad", "tekla structures": "Tekla"}
RESTART = {"Revit": True, "AutoCAD": True, "SketchUp": True, "Archicad": False, "Tekla": False}


class UpdateError(Exception):
    """A step of the update refused or failed: nothing after it ran."""


def host_name(text):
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


# --------------------------------------------------------------------------- versions

def parse_version(text):
    """'v1.2.3' / '1.2.3' / '1.2' -> (1, 2, 3) / (1, 2, 0); anything else (a pre-release, garbage) -> None."""
    m = re.match(r"^\s*v?(\d+)\.(\d+)(?:\.(\d+))?\s*$", text or "")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)) if m else None


def is_newer(latest, installed):
    """True only when both are versions and latest is higher (an unknown installed version never asks to update)."""
    a, b = parse_version(latest), parse_version(installed)
    return a is not None and b is not None and a > b


def show_version(v):
    p = parse_version(v)
    return "{}.{}.{}".format(*p) if p else (v or "unknown")


def installed_version(host, appdata=None):
    """BRIDGE_VERSION of this app's installed bridge (data folder), else of the bridge next to this file (a checkout)."""
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (os.path.join(data_dir(host, appdata), "bridge.py"), os.path.join(here, "bridge.py"),
              os.path.join(here, "t3lab_{}_bridge.py".format(HOSTS[host]["folder"][5:].lower()))):
        try:
            with open(p, "r", encoding="utf-8") as f:
                m = re.search(r'^BRIDGE_VERSION = "([^"]+)"', f.read(), re.M)
            if m:
                return m.group(1)
        except OSError:
            continue
    return None


BUILD_FILE = "installed_build.json"


def installed_build(host, appdata=None):
    """{"version", "assets": {name: sha256}} of the release the Update button last installed in full, else {}."""
    try:
        with open(os.path.join(data_dir(host, appdata), BUILD_FILE), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_build(host, info, appdata=None):
    """Remember which build of info["latest"] is installed, so a release rebuilt under the same version is offered again."""
    record = dict(version=info["latest"], assets={n: a.get("sha256") for n, a in info["assets"].items() if a.get("sha256")})
    path = os.path.join(data_dir(host, appdata), BUILD_FILE)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".part", "w", encoding="utf-8") as f:
            json.dump(record, f)
        os.replace(path + ".part", path)
    except OSError:
        pass


def rebuilt(host, latest, assets, appdata=None):
    """True when the release of the installed version was rebuilt (same tag, other files) since the Update button installed it."""
    record = installed_build(host, appdata)
    if show_version(record.get("version")) != show_version(latest) or not isinstance(record.get("assets"), dict):
        return False
    new = {n: a.get("sha256") for n, a in assets.items() if a.get("sha256")}
    return any(n in record["assets"] and record["assets"][n] != d for n, d in new.items())


# --------------------------------------------------------------------------- where a download may come from

def url_ok(url, hosts=DOWNLOAD_HOSTS):
    """An https URL on one of hosts, with no user, password or port."""
    try:
        u = urllib.parse.urlsplit(url or "")
        return u.scheme == "https" and (u.hostname or "") in hosts and u.port is None and not u.username and not u.password
    except ValueError:
        return False


def page_ok(url, host):
    """The repo's own release page on github.com: the only page the button opens."""
    return url_ok(url, ("github.com",)) and \
        urllib.parse.urlsplit(url).path.startswith("/{}/{}/releases".format(OWNER, HOSTS[host]["repo"]))


def releases_page(host):
    return "https://github.com/{}/{}/releases/latest".format(OWNER, HOSTS[host]["repo"])


# --------------------------------------------------------------------------- check

def _open(url, timeout, opener=None):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT})
    return (opener or urllib.request.urlopen)(req, timeout=timeout)


def fetch_latest(host, timeout=CHECK_TIMEOUT, opener=None):
    """(status, release or reason): ('ok', {...}), ('none', '404'), ('offline', why), ('error', why)."""
    url = API.format(owner=OWNER, repo=HOSTS[host]["repo"])
    try:
        resp = _open(url, timeout, opener)
        try:
            data = json.loads(resp.read().decode("utf-8"))
        finally:
            try:
                resp.close()
            except Exception:  # noqa: BLE001 - a fake response in tests may not close
                pass
        if not isinstance(data, dict):
            return "error", "unexpected answer from GitHub"
        return "ok", data
    except urllib.error.HTTPError as ex:
        if ex.code == 404:
            return "none", "no release yet"
        return "error", "GitHub answered HTTP {}".format(ex.code)
    except (urllib.error.URLError, OSError) as ex:      # no network, DNS, refused, timeout (socket.timeout is an OSError)
        return "offline", str(getattr(ex, "reason", ex) or ex)
    except ValueError:
        return "error", "unexpected answer from GitHub"


def pick_assets(host, release):
    """{name: {url, size, sha256}} for every asset this app's update needs, and why it cannot install (None when it can)."""
    found = {}
    for a in release.get("assets") or []:
        if isinstance(a, dict) and a.get("name") in HOSTS[host]["assets"]:
            digest = a.get("digest") or ""
            found[a["name"]] = dict(url=a.get("browser_download_url") or "", size=a.get("size"),
                                    sha256=digest[7:].lower() if digest.startswith("sha256:") else None)
    missing = [n for n in HOSTS[host]["assets"] if n not in found]
    if missing:
        return found, "the release has no " + ", ".join(missing)
    bad = [n for n, a in found.items() if not url_ok(a["url"])]
    if bad:
        return found, "{} is not served from GitHub".format(", ".join(bad))
    return found, None


def check(host, installed=None, timeout=CHECK_TIMEOUT, opener=None, appdata=None):
    """What the Update button shows. state: update | latest | offline | error. Never downloads anything."""
    installed = installed or installed_version(host, appdata)
    info = dict(host=host, installed=show_version(installed), latest=None, tag=None, page=releases_page(host), assets={},
                installable=False, why=None)
    status, data = fetch_latest(host, timeout, opener)
    if status == "none":
        info.update(state="latest", why="no release published yet")
        return info
    if status != "ok":
        info.update(state=status, why=data)
        return info
    tag = data.get("tag_name") or ""
    info.update(tag=tag, latest=show_version(tag) if parse_version(tag) else None)
    if page_ok(data.get("html_url"), host):
        info["page"] = data["html_url"]
    if data.get("draft") or data.get("prerelease") or parse_version(tag) is None:
        info.update(state="latest", why="the newest release is not a version tag")
        return info
    assets, why = pick_assets(host, data)
    if not is_newer(tag, installed):
        if why is None and parse_version(tag) == parse_version(installed) and rebuilt(host, tag, assets, appdata):
            info.update(state="update", assets=assets, installable=True, rebuilt=True)   # same version, new files
        else:
            info["state"] = "latest"
        return info
    info.update(state="update", assets=assets, installable=why is None, why=why)
    return info


def headline(info):
    """The first line of the button's answer (the add-ins add what the reload did)."""
    if info["state"] == "update" and info.get("rebuilt"):
        return "Update {} to its newest build? (the release was rebuilt with fixes)".format(info["latest"])
    if info["state"] == "update":
        return "Update to {}? (installed {})".format(info["latest"], info["installed"])
    if info["state"] == "latest":
        return "You have the latest version ({}).".format(info["installed"])
    if info["state"] == "offline":
        return "Couldn't check for updates (offline)."
    return "Couldn't check for updates ({}).".format(info.get("why") or "error")


def plan(info):
    """What a Yes does, in the words of the dialog."""
    host = info["host"]
    h = HOSTS[host]
    if not info.get("installable"):
        return "It can't be installed from here: {}. The release page opens instead.".format(info.get("why"))
    names = " and ".join(h["assets"])
    how = {
        "Revit": "runs its install.ps1 for your user (no admin; AI app settings are kept)",
        "Tekla": "runs its install.ps1 for your user (no admin; it stops the Tekla agents, AI app settings are kept)",
        "AutoCAD": "copies the add-in to %APPDATA%\\Autodesk\\ApplicationPlugins and the bridge to %APPDATA%\\T3LabCAD",
        "SketchUp": "copies the bridge to %APPDATA%\\T3LabSketchUp and the extension to SketchUp's Plugins folder",
        "Archicad": "copies the bridge to %APPDATA%\\T3LabArchicad",
    }[host]
    after = "Restart {} when it finishes.".format(host) if RESTART[host] else "No restart needed."
    return ("Downloads {} of {} from GitHub to %TEMP%, checks its SHA-256, and {}. A console window shows each step. {}"
            .format(names, info["tag"], how, after))


def lines(info):
    """key=value lines for the add-ins (no JSON parser in the Revit / AutoCAD loader); no line breaks inside a value."""
    out = dict(state=info["state"], installed=info["installed"], latest=info.get("latest") or "", tag=info.get("tag") or "",
               page=info["page"], installable="1" if info.get("installable") else "0", why=info.get("why") or "",
               headline=headline(info), plan=plan(info) if info["state"] == "update" else "")
    return "".join("{}={}\n".format(k, str(v).replace("\r", " ").replace("\n", " ")) for k, v in out.items())


# --------------------------------------------------------------------------- download and install (after the user's Yes)

class _CheckedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not url_ok(newurl):
            raise UpdateError("the download was redirected off GitHub ({}): refused".format(urllib.parse.urlsplit(newurl).hostname))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url, dest, sha256=None, opener=None, timeout=DOWNLOAD_TIMEOUT):
    """url -> dest (through dest.part), every hop on DOWNLOAD_HOSTS, the SHA-256 checked when GitHub lists one."""
    if not url_ok(url):
        raise UpdateError("not a GitHub download: " + url)
    if opener is None:
        opener = urllib.request.build_opener(_CheckedRedirect()).open
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/octet-stream"})
    part = dest + ".part"
    digest = hashlib.sha256()
    try:
        resp = opener(req, timeout=timeout)
        final = resp.geturl() if hasattr(resp, "geturl") else url
        if not url_ok(final):
            raise UpdateError("the download ended off GitHub: refused")
        with open(part, "wb") as f:
            while True:
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                digest.update(chunk)
                f.write(chunk)
    except UpdateError:
        _remove(part)
        raise
    except (urllib.error.URLError, OSError) as ex:
        _remove(part)
        raise UpdateError("download failed: {}".format(getattr(ex, "reason", ex)))
    if sha256 and digest.hexdigest() != sha256.lower():
        _remove(part)
        raise UpdateError("{} does not match the SHA-256 GitHub lists for it: refused".format(os.path.basename(dest)))
    os.replace(part, dest)
    return dest


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def safe_extract(zip_path, dest):
    """Unzip, refusing any entry that would land outside dest (absolute paths, '..')."""
    root = os.path.realpath(dest)
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            target = os.path.realpath(os.path.join(root, name))
            if not (target == root or target.startswith(root + os.sep)) or os.path.isabs(name) or name.startswith(("/", "\\")):
                raise UpdateError("{} has an entry outside its folder ({}): refused".format(os.path.basename(zip_path), name))
        z.extractall(root)
    return root


OLD_MARK = ".t3lab-old"


def copy_tree(src, dst, in_use):
    """Copy every file of src into dst. A file the app has loaded (the AutoCAD loader DLL with the ribbon icons) cannot be
    overwritten, but Windows lets it be renamed: it moves aside to <name>.t3lab-old<n> and the new file takes its place, so
    the next start of the app loads the new one. Left-over .t3lab-old files go at the next copy (once the app let go of them).
    Only a file that can be neither replaced nor renamed goes to in_use."""
    copied = 0
    for folder, _, names in os.walk(src):
        rel = os.path.relpath(folder, src)
        target = os.path.join(dst, rel) if rel != "." else dst
        os.makedirs(target, exist_ok=True)
        for old in os.listdir(target):
            if OLD_MARK in old:
                try:
                    os.remove(os.path.join(target, old))
                except OSError:
                    pass                      # still loaded: the next update removes it
        for name in names:
            new, dest = os.path.join(folder, name), os.path.join(target, name)
            if same_file(new, dest):
                continue                      # nothing to replace (a loaded DLL of the same build stays as it is)
            try:
                shutil.copy2(new, dest)
                copied += 1
                continue
            except OSError:
                pass
            aside = next(dest + OLD_MARK + str(n) for n in range(1, 1000) if not os.path.exists(dest + OLD_MARK + str(n)))
            try:
                os.replace(dest, aside)
                shutil.copy2(new, dest)
                copied += 1
            except OSError:
                if not os.path.exists(dest) and os.path.exists(aside):
                    try:
                        os.replace(aside, dest)   # put the old one back rather than leave nothing
                    except OSError:
                        pass
                in_use.append(dest)
    return copied


def same_file(a, b):
    """True when b exists with exactly a's bytes."""
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            return fa.read() == fb.read()
    except OSError:
        return False


def prune_loaders(bundle):
    """AutoCAD: the release names each loader after its build (T3LabCAD.Loader.<hash>.dll, see scripts/package.py), so an
    update never has to overwrite the DLL AutoCAD holds: PackageContents.xml points to the new one, which loads at the next
    start. Here the loaders PackageContents.xml no longer names go (a loaded one stays until the next update). Returns how many."""
    try:
        with open(os.path.join(bundle, "PackageContents.xml"), encoding="utf-8") as f:
            named = {os.path.normcase(os.path.normpath(os.path.join(bundle, m)))
                     for m in re.findall(r'ModuleName="([^"]+)"', f.read())}
    except OSError:
        return 0
    if not named:
        return 0
    gone = 0
    for folder in glob.glob(os.path.join(bundle, "Contents", "*")):
        for path in glob.glob(os.path.join(folder, "T3LabCAD.Loader*.dll")) + glob.glob(os.path.join(folder, "T3LabCAD.Loader*.pdb")):
            if os.path.normcase(os.path.normpath(path[:-4] + ".dll")) in named:
                continue
            try:
                os.remove(path)
                gone += 1
            except OSError:
                pass
    return gone


def sketchup_plugins(appdata=None):
    """The Plugins folders of the SketchUp versions that already have this extension (%APPDATA%\\SketchUp\\SketchUp <year>
    \\SketchUp\\Plugins), newest first: where Update from the Agent Bar or the command line puts the .rbz when SketchUp did
    not pass --plugins."""
    found = glob.glob(os.path.join(appdata or APPDATA, "SketchUp", "SketchUp *", "SketchUp", "Plugins"))
    return sorted((p for p in found if os.path.isfile(os.path.join(p, "t3lab_sketchup_mcp.rb"))), reverse=True)


def powershell(script, args):
    return ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script] + list(args)


def install(host, info, work=None, appdata=None, plugins=None, opener=None, run=None, say=print):
    """Download the release info names and install it. Returns {ok, restart, in_use, steps}; raises UpdateError."""
    if info.get("state") != "update" or not info.get("installable"):
        raise UpdateError(info.get("why") or "nothing to install")
    appdata = appdata or APPDATA
    run = run or subprocess.call
    work = work or os.path.join(tempfile.gettempdir(), "T3LabUpdate", "{}-{}".format(host, info["latest"]))
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    files = {}
    for name in HOSTS[host]["assets"]:
        a = info["assets"][name]
        say("Download {} ({}) ...".format(name, info["tag"]))
        files[name] = download(a["url"], os.path.join(work, name), a.get("sha256"), opener)
        say("  OK, SHA-256 " + ("checked" if a.get("sha256") else "not listed by GitHub"))
    folder = HOSTS[host]["folder"]
    result = dict(ok=True, restart=RESTART[host], in_use=[], steps=[])
    if host == "Revit":
        unpacked = safe_extract(files["T3LabRevitMCP.zip"], os.path.join(work, "unpacked"))
        script = os.path.join(unpacked, "T3LabRevitMCP", "install.ps1")
        if not os.path.isfile(script):
            raise UpdateError("T3LabRevitMCP.zip has no T3LabRevitMCP/install.ps1")
        say("Run install.ps1 -Source T3LabRevitMCP.zip -Yes -NoClients ...")
        code = run(powershell(script, ["-Source", files["T3LabRevitMCP.zip"], "-Yes", "-NoClients"]))
        result.update(ok=code == 0, steps=["install.ps1 exit code {}".format(code)])
    elif host == "Tekla":
        say("Run install.ps1 -Source T3LabTekla.zip -NoRegister ...")
        code = run(powershell(files["install.ps1"], ["-Source", files["T3LabTekla.zip"], "-NoRegister"]))
        result.update(ok=code == 0, steps=["install.ps1 exit code {}".format(code)])
    else:
        unpacked = safe_extract(files[HOSTS[host]["assets"][0]], os.path.join(work, "unpacked"))
        src = os.path.join(unpacked, folder)
        if not os.path.isdir(src):
            raise UpdateError("{} has no {}/ folder".format(HOSTS[host]["assets"][0], folder))
        n = copy_tree(src, os.path.join(appdata, folder), result["in_use"])
        result["steps"].append("{} files -> {}".format(n, os.path.join(appdata, folder)))
        if host == "AutoCAD":
            bundle = os.path.join(unpacked, "T3LabCAD.bundle")
            if os.path.isdir(bundle):
                dst = os.path.join(appdata, "Autodesk", "ApplicationPlugins", "T3LabCAD.bundle")
                n = copy_tree(bundle, dst, result["in_use"])
                result["steps"].append("{} files -> {}".format(n, dst))
                gone = prune_loaders(dst)
                if gone:
                    result["steps"].append("{} old loader file(s) removed".format(gone))
        if host == "SketchUp":
            rbz = next((p for p in (os.path.join(src, "T3LabSketchUp.rbz"), os.path.join(unpacked, "T3LabSketchUp.rbz"))
                        if os.path.isfile(p)), os.path.join(src, "T3LabSketchUp.rbz"))
            targets = [plugins] if plugins and os.path.isdir(plugins) else sketchup_plugins(appdata)
            if targets and os.path.isfile(rbz):
                for t in targets:
                    safe_extract(rbz, t)
                    result["steps"].append("extension -> " + t)
            else:
                result["steps"].append("extension not installed: Extension Manager > Install Extension > " + rbz)
        for s in result["steps"]:
            say("  " + s)
        result["ok"] = not result["in_use"] or result["restart"]
    if result["in_use"]:
        say("In use (left as they were; restart {} and press Update again): {}".format(host, ", ".join(result["in_use"])))
    elif result["ok"]:
        save_build(host, info, appdata)
    return result


# --------------------------------------------------------------------------- reload (the Update button when there is nothing newer)

def reload(host, appdata=None, run=None, popen=None):
    """Restart this app's MCP server from outside the app (Agent Bar, command line): (done, text).
    Revit / AutoCAD: bridge.py reload (the add-in loads its core again); SketchUp: only from inside SketchUp;
    Tekla: the running agents stop and every installed one starts again; Archicad: no server of ours runs between calls."""
    appdata = appdata or APPDATA
    run = run or subprocess.call
    popen = popen or subprocess.Popen
    here = data_dir(host, appdata)
    if host == "Archicad":
        return True, "Archicad needs no reload: each AI app's bridge talks to Archicad's own API and reads the settings before every call."
    if host == "Tekla":
        if os.name == "nt":
            run(["taskkill.exe", "/F", "/IM", "T3LabTekla.exe"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        started = 0
        agents = os.path.join(here, "agent")
        for version in sorted(os.listdir(agents)) if os.path.isdir(agents) else []:
            exe = os.path.join(agents, version, "T3LabTekla.exe")
            if os.path.isfile(exe):
                try:
                    popen([exe, "--wait=30"], cwd=os.path.dirname(exe), close_fds=True,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0))
                    started += 1
                except OSError:
                    pass
        if not started:
            return False, "No Tekla agent is installed in {}: install again.".format(agents)
        return True, "MCP server reloaded ({} Tekla agent{} restarted).".format(started, "" if started == 1 else "s")
    if host == "SketchUp":
        return False, "Reload it from SketchUp: Extensions > T3Lab MCP > Update."
    bridge = os.path.join(here, "bridge.py")
    if not os.path.isfile(bridge):
        return False, "{} is not installed here ({}).".format(host, bridge)
    code = run([sys.executable, "-I", bridge, "reload"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return (True, "MCP server reloaded.") if code == 0 else (False, "{} is not running: it starts the MCP server when it opens.".format(host))


# --------------------------------------------------------------------------- command line

def _arg(argv, name, default=None):
    return next((a.split("=", 1)[1] for a in argv if a.startswith("--" + name + "=")), default)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    try:
        host = host_name(_arg(argv, "host") or own_host())
    except ValueError as ex:
        print(json.dumps({"error_code": "bad_arguments", "message": str(ex), "nothing_ran": True}))
        return 2
    if "--reload" in argv:
        done, text = reload(host)
        print(json.dumps({"reloaded": done, "message": text}, ensure_ascii=False))
        return 0 if done else 1
    if "--install" in argv:
        return _install_cli(host, argv)
    info = check(host, _arg(argv, "installed"))
    if "--check" in argv:
        text = lines(info) if "--lines" in argv else json.dumps(info, ensure_ascii=False, indent=2) + "\n"
        out = _arg(argv, "out")
        if out:
            with open(out + ".part", "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(out + ".part", out)
        else:
            sys.stdout.write(text)
        return 0
    # the terminal: check, then ask
    print(headline(info))
    if info["state"] != "update":
        return 0
    print(plan(info))
    if not info["installable"]:
        print("Release page: " + info["page"])
        return 1
    try:
        yes = input("Update now? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        yes = False
    if not yes:
        print("Nothing changed.")
        return 0
    return _install_cli(host, argv + ["--expect=" + info["latest"]], info)


def _install_cli(host, argv, info=None):
    """--install --expect=X.Y.Z: the version the user said Yes to; a newer or other latest release is not installed."""
    expect = _arg(argv, "expect")
    code = 1
    try:
        if not parse_version(expect or ""):
            raise UpdateError("--install needs --expect=<the version you said Yes to>")
        info = info or check(host, _arg(argv, "installed"))
        if info["state"] != "update" or info["latest"] != show_version(expect):
            raise UpdateError("the latest release is {} (installed {}), not {}: nothing installed".format(
                info.get("latest") or "unknown", info["installed"], show_version(expect)))
        print("T3Lab {} MCP: update {} -> {}".format(host, info["installed"], info["latest"]))
        result = install(host, info, plugins=_arg(argv, "plugins"))
        if result["ok"]:
            print("Done." + (" Restart {} to finish.".format(host) if result["restart"] else ""))
            code = 0
        else:
            print("The installer reported a problem (see above). Release page: " + info["page"])
    except UpdateError as ex:
        print("Not updated: {}".format(ex))
        if info:
            print("Release page: " + info["page"])
    if "--pause" in argv:
        try:
            input("Press Enter to close this window.")
        except EOFError:
            pass
    return code


if __name__ == "__main__":
    sys.exit(main())
