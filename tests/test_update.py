"""Update button (bridge/t3lab_update.py + bridge.py update), no network and no host app needed. Same file in every T3Lab MCP repo.

1. Versions: vX.Y.Z / X.Y / garbage; newer only when both are versions and the release is higher.
2. Check with a fake GitHub: newer release -> update (+ the installer assets, their SHA-256), same / older -> latest,
   404 (no release yet) -> latest, no network / timeout -> offline, rate limit / bad JSON -> error. The words the add-ins show.
3. Refusals: an asset that is missing or not on GitHub's hosts, a release page that is not this repo's, a redirect off GitHub,
   a SHA-256 that does not match, a zip entry outside its folder, --install without --expect or for another version.
4. Install with fake downloads: AutoCAD / Archicad / SketchUp copy the zip's folders, Revit / Tekla run the release's
   install.ps1 (a fake runner: nothing really runs); --lines is what the Revit / AutoCAD loaders read.
5. Every bridge has the update command; this repo's release.yml publishes the assets HOSTS names for its app.
"""

import glob
import hashlib
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import urllib.error
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bridge"))
import t3lab_update as u  # noqa: E402

BRIDGE = glob.glob(os.path.join(ROOT, "bridge", "t3lab_*_bridge.py"))[0]
SOURCE = open(BRIDGE, encoding="utf-8").read()
HOST = re.search(r'^HOST = "([^"]+)"', SOURCE, re.M).group(1)
FAILED = []


def check(label, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + label + ("" if ok else "  " + str(detail)[:300]))
    if not ok:
        FAILED.append(label)


class Resp(io.BytesIO):
    def __init__(self, data, url):
        super().__init__(data)
        self.url = url

    def geturl(self):
        return self.url


def github(release=None, error=None):
    """A fake urlopen: the API answer (release dict) or an exception."""
    def opener(req, timeout=None):
        if error is not None:
            raise error
        return Resp(json.dumps(release).encode(), req.full_url)
    return opener


def release(host, tag, digests=None, names=None, url_host="github.com"):
    repo = u.HOSTS[host]["repo"]
    assets = []
    for name in names or u.HOSTS[host]["assets"]:
        a = dict(name=name, size=10, browser_download_url="https://{}/{}/{}/releases/download/{}/{}".format(
            url_host, u.OWNER, repo, tag, name))
        if digests and name in digests:
            a["digest"] = "sha256:" + digests[name]
        assets.append(a)
    return dict(tag_name=tag, html_url="https://github.com/{}/{}/releases/tag/{}".format(u.OWNER, repo, tag), assets=assets)


def zip_bytes(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def main():
    # 1. versions
    check("parse v1.2.3", u.parse_version("v1.2.3") == (1, 2, 3))
    check("parse 1.2 -> 1.2.0", u.parse_version("1.2") == (1, 2, 0))
    check("parse garbage / pre-release -> None", u.parse_version("latest") is None and u.parse_version("1.2.3-beta") is None)
    check("1.10.0 is newer than 1.9.9", u.is_newer("v1.10.0", "1.9.9"))
    check("1.1.0 is not newer than 1.1.0", not u.is_newer("v1.1.0", "1.1.0"))
    check("an older release is not newer", not u.is_newer("v1.0.9", "1.1.0"))
    check("unknown installed version never asks", not u.is_newer("v9.0.0", None) and not u.is_newer("x", "1.0.0"))

    # 2. check, every answer of GitHub
    for host in u.HOSTS:
        info = u.check(host, "1.1.0", opener=github(release(host, "v1.2.0", {n: "ab" * 32 for n in u.HOSTS[host]["assets"]})))
        check(host + ": newer release -> update, installable", info["state"] == "update" and info["installable"]
              and info["latest"] == "1.2.0" and set(info["assets"]) == set(u.HOSTS[host]["assets"]), info)
    info = u.check(HOST, "1.1.0", opener=github(release(HOST, "v1.2.0")))
    check("headline asks", u.headline(info) == "Update to 1.2.0? (installed 1.1.0)", u.headline(info))
    check("plan says what a Yes does", "Downloads" in u.plan(info) and "SHA-256" in u.plan(info), u.plan(info))
    info = u.check(HOST, "1.1.0", opener=github(release(HOST, "v1.1.0")))
    check("same version -> latest", info["state"] == "latest" and u.headline(info) == "You have the latest version (1.1.0).", info)
    check("older release -> latest", u.check(HOST, "1.1.0", opener=github(release(HOST, "v1.0.0")))["state"] == "latest")
    e404 = urllib.error.HTTPError(u.API, 404, "Not Found", {}, io.BytesIO(b"{}"))
    info = u.check(HOST, "1.1.0", opener=github(error=e404))
    check("404 (no release yet) -> latest", info["state"] == "latest" and "1.1.0" in u.headline(info), info)
    info = u.check(HOST, "1.1.0", opener=github(error=urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed"))))
    check("no network -> offline", info["state"] == "offline" and u.headline(info) == "Couldn't check for updates (offline).", info)
    check("timeout -> offline", u.check(HOST, "1.1.0", opener=github(error=socket.timeout("timed out")))["state"] == "offline")
    e403 = urllib.error.HTTPError(u.API, 403, "rate limited", {}, io.BytesIO(b"{}"))
    info = u.check(HOST, "1.1.0", opener=github(error=e403))
    check("rate limit -> error, said", info["state"] == "error" and "403" in u.headline(info), info)

    def bad_json(req, timeout=None):
        return Resp(b"<html>", req.full_url)
    check("bad JSON -> error", u.check(HOST, "1.1.0", opener=bad_json)["state"] == "error")
    draft = dict(release(HOST, "v2.0.0"), prerelease=True)
    check("a pre-release is not offered", u.check(HOST, "1.1.0", opener=github(draft))["state"] == "latest")
    out = u.lines(u.check(HOST, "1.1.0", opener=github(release(HOST, "v1.2.0"))))
    kv = dict(line.split("=", 1) for line in out.splitlines())
    check("--lines: key=value the loaders read", kv.get("state") == "update" and kv.get("latest") == "1.2.0"
          and kv.get("installable") == "1" and kv.get("headline", "").startswith("Update to"), out)

    # 3. refusals
    info = u.check(HOST, "1.1.0", opener=github(release(HOST, "v1.2.0", names=["other.zip"])))
    check("missing installer asset -> not installable", info["state"] == "update" and not info["installable"]
          and "no " in info["why"], info)
    info = u.check(HOST, "1.1.0", opener=github(release(HOST, "v1.2.0", url_host="evil.example.com")))
    check("asset not on GitHub -> not installable", not info["installable"] and "not served from GitHub" in info["why"], info)
    check("plan of a refused update opens the page", "release page" in u.plan(info), u.plan(info))
    fake = release(HOST, "v1.2.0")
    fake["html_url"] = "https://github.com/someone/else/releases/tag/v1.2.0"
    check("a release page of another repo is not opened", u.check(HOST, "1.1.0", opener=github(fake))["page"]
          == u.releases_page(HOST))
    check("url_ok: https on GitHub only", u.url_ok("https://objects.githubusercontent.com/x") and not u.url_ok("http://github.com/x")
          and not u.url_ok("https://github.com.evil.example/x") and not u.url_ok("https://user@github.com/x")
          and not u.url_ok("https://github.com:8443/x"))
    tmp = tempfile.mkdtemp(prefix="t3lab_update_test_")
    try:
        u.download("https://github.com/x/y", os.path.join(tmp, "a.zip"),
                   opener=lambda req, timeout=None: Resp(b"data", "https://evil.example.com/a.zip"))
        check("download that ends off GitHub is refused", False)
    except u.UpdateError:
        check("download that ends off GitHub is refused", not os.path.exists(os.path.join(tmp, "a.zip")))
    try:
        u._CheckedRedirect().redirect_request(None, None, 302, "Found", {}, "https://evil.example.com/a.zip")
        check("a redirect off GitHub is refused", False)
    except u.UpdateError:
        check("a redirect off GitHub is refused", True)
    try:
        u.download("https://github.com/x/y", os.path.join(tmp, "b.zip"), sha256="00" * 32,
                   opener=lambda req, timeout=None: Resp(b"data", req.full_url))
        check("wrong SHA-256 is refused", False)
    except u.UpdateError:
        check("wrong SHA-256 is refused", not os.path.exists(os.path.join(tmp, "b.zip")))
    good = u.download("https://github.com/x/y", os.path.join(tmp, "c.zip"), sha256=hashlib.sha256(b"data").hexdigest(),
                      opener=lambda req, timeout=None: Resp(b"data", req.full_url))
    check("matching SHA-256 is kept", open(good, "rb").read() == b"data")
    evil = os.path.join(tmp, "evil.zip")
    with open(evil, "wb") as f:
        f.write(zip_bytes({"../outside.txt": "x"}))
    try:
        u.safe_extract(evil, os.path.join(tmp, "x"))
        check("zip entry outside its folder is refused", False)
    except u.UpdateError:
        check("zip entry outside its folder is refused", not os.path.exists(os.path.join(tmp, "outside.txt")))

    # 4. install with fake downloads
    for host in u.HOSTS:
        folder = u.HOSTS[host]["folder"]
        files = {folder + "/bridge.py": 'BRIDGE_VERSION = "1.2.0"\n', folder + "/t3lab_update.py": "#"}
        if host == "AutoCAD":
            files["T3LabCAD.bundle/PackageContents.xml"] = "<x/>"
        if host == "SketchUp":
            files["T3LabSketchUp/T3LabSketchUp.rbz"] = zip_bytes({"t3lab_sketchup_mcp.rb": "# new"})   # package.py's layout
        if host == "Revit":
            files = {"T3LabRevitMCP/install.ps1": "# installer"}
        blobs = {n: (zip_bytes(files) if n.endswith(".zip") else b"# tekla installer") for n in u.HOSTS[host]["assets"]}
        digests = {n: hashlib.sha256(b).hexdigest() for n, b in blobs.items()}
        info = u.check(host, "1.1.0", opener=github(release(host, "v1.2.0", digests)))

        def opener(req, timeout=None, blobs=blobs):
            return Resp(blobs[req.full_url.rsplit("/", 1)[1]], req.full_url)
        appdata = os.path.join(tmp, host, "appdata")
        plugins = os.path.join(tmp, host, "Plugins")
        os.makedirs(plugins)
        ran = []
        result = u.install(host, info, work=os.path.join(tmp, host, "work"), appdata=appdata, plugins=plugins, opener=opener,
                           run=lambda cmd: ran.append(cmd) or 0, say=lambda s: None)
        if host in ("Revit", "Tekla"):
            check(host + ": runs the release's install.ps1 for this user", result["ok"] and len(ran) == 1
                  and ran[0][0] == "powershell.exe" and ran[0][5].endswith("install.ps1") and "-Source" in ran[0], ran)
        else:
            check(host + ": copies the zip's folder into the data folder", result["ok"] and not ran and
                  u.installed_version(host, appdata) == "1.2.0", result)
        check(host + ": the installed build is remembered", u.installed_build(host, appdata).get("version") == "1.2.0"
              and u.installed_build(host, appdata).get("assets") == digests, u.installed_build(host, appdata))
        if host == "AutoCAD":
            check("AutoCAD: the bundle goes to ApplicationPlugins", os.path.isfile(os.path.join(
                appdata, "Autodesk", "ApplicationPlugins", "T3LabCAD.bundle", "PackageContents.xml")))
        if host == "SketchUp":
            check("SketchUp: the extension goes into Plugins", os.path.isfile(os.path.join(plugins, "t3lab_sketchup_mcp.rb")))
            # Update from the Agent Bar passes no --plugins: the .rbz goes to the SketchUp versions that have the extension
            app2 = os.path.join(tmp, host, "appdata2")
            have = os.path.join(app2, "SketchUp", "SketchUp 2025", "SketchUp", "Plugins")
            other = os.path.join(app2, "SketchUp", "SketchUp 2024", "SketchUp", "Plugins")
            os.makedirs(other)
            os.makedirs(have)
            with open(os.path.join(have, "t3lab_sketchup_mcp.rb"), "w") as f:
                f.write("# old")
            u.install(host, info, work=os.path.join(tmp, host, "work2"), appdata=app2, opener=opener,
                      run=lambda cmd: 0, say=lambda s: None)
            with open(os.path.join(have, "t3lab_sketchup_mcp.rb")) as f:
                check("SketchUp without --plugins: the extension is updated where it is installed", f.read() == "# new")
            check("SketchUp without --plugins: a version without it is left alone", not os.listdir(other))
    # a loaded file (the AutoCAD loader DLL with the ribbon icons) is renamed aside and replaced, not left old
    src, dst = os.path.join(tmp, "ct", "src"), os.path.join(tmp, "ct", "dst")
    for d, text in ((src, "new"), (dst, "old")):
        os.makedirs(d)
        with open(os.path.join(d, "Loader.dll"), "w") as f:
            f.write(text)
    locked = os.path.join(dst, "Loader.dll")
    real_copy, real_replace = u.shutil.copy2, u.os.replace

    def copy_locked(a, b, **kw):
        if os.path.abspath(b) == os.path.abspath(locked) and os.path.exists(locked) and open(locked).read() == "old":
            raise PermissionError(13, "in use")      # Windows: a loaded DLL cannot be overwritten, only renamed
        return real_copy(a, b, **kw)
    u.shutil.copy2 = copy_locked
    try:
        in_use = []
        u.copy_tree(src, dst, in_use)
        asides = sorted(n for n in os.listdir(dst) if u.OLD_MARK in n)
        check("locked file: renamed aside and the new one copied", not in_use and open(locked).read() == "new"
              and asides == ["Loader.dll" + u.OLD_MARK + "1"], (in_use, asides))
        u.copy_tree(src, dst, [])
        check("locked file: the aside copy goes at the next copy", not [n for n in os.listdir(dst) if u.OLD_MARK in n])
        with open(locked, "w") as f:
            f.write("old")

        def no_rename(a, b):
            raise PermissionError(13, "in use")
        u.os.replace = no_rename
        in_use = []
        u.copy_tree(src, dst, in_use)
        check("locked file that cannot be renamed: reported in use, old file kept", in_use == [locked]
              and open(locked).read() == "old")
    finally:
        u.shutil.copy2, u.os.replace = real_copy, real_replace

    # a file already the same is not copied again (a loaded DLL of the same build is never touched)
    in_use = []
    u.shutil.copy2 = copy_locked
    try:
        with open(locked, "w") as f:
            f.write("new")
        u.copy_tree(src, dst, in_use)
        check("same file: left as it is, nothing in use", not in_use and not [n for n in os.listdir(dst) if u.OLD_MARK in n])
    finally:
        u.shutil.copy2 = real_copy

    # AutoCAD: loaders are named after their build; PackageContents.xml names the new one, the others go
    bundle = os.path.join(tmp, "bundle")
    for series in ("R24", "R25"):
        os.makedirs(os.path.join(bundle, "Contents", series))
    for rel in ("Contents/R24/T3LabCAD.Loader.dll", "Contents/R24/T3LabCAD.Loader.pdb", "Contents/R24/T3LabCAD.Loader.aaaa.dll",
                "Contents/R24/T3LabCAD.Core.dll", "Contents/R25/T3LabCAD.Loader.bbbb.dll"):
        open(os.path.join(bundle, rel), "w").close()
    with open(os.path.join(bundle, "PackageContents.xml"), "w") as f:
        f.write('<x ModuleName="./Contents/R24/T3LabCAD.Loader.aaaa.dll"/><x ModuleName="./Contents/R25/T3LabCAD.Loader.bbbb.dll"/>')
    gone = u.prune_loaders(bundle)
    left = sorted(os.listdir(os.path.join(bundle, "Contents", "R24")))
    check("old loaders not in PackageContents.xml are removed", gone == 2 and left == ["T3LabCAD.Core.dll", "T3LabCAD.Loader.aaaa.dll"]
          and os.listdir(os.path.join(bundle, "Contents", "R25")) == ["T3LabCAD.Loader.bbbb.dll"], (gone, left))

    # a release rebuilt under the same version is offered again (the build the button installed is remembered)
    app3 = os.path.join(tmp, "rebuilt")
    old = {n: "aa" * 32 for n in u.HOSTS[HOST]["assets"]}
    new = {n: "bb" * 32 for n in u.HOSTS[HOST]["assets"]}
    u.save_build(HOST, dict(latest="1.2.0", assets={n: dict(sha256=d) for n, d in old.items()}), app3)
    info = u.check(HOST, "1.2.0", opener=github(release(HOST, "v1.2.0", new)), appdata=app3)
    check("same version, rebuilt release: update, installable", info["state"] == "update" and info.get("rebuilt")
          and info["installable"] and "newest build" in u.headline(info), info)
    info = u.check(HOST, "1.2.0", opener=github(release(HOST, "v1.2.0", old)), appdata=app3)
    check("same version, same build: latest", info["state"] == "latest", info)
    info = u.check(HOST, "1.2.0", opener=github(release(HOST, "v1.2.0", new)), appdata=os.path.join(tmp, "norecord"))
    check("same version, no record of the build: latest", info["state"] == "latest", info)

    try:
        u.install(HOST, dict(state="latest"), say=lambda s: None)
        check("install refuses when there is nothing newer", False)
    except u.UpdateError:
        check("install refuses when there is nothing newer", True)

    # the command line: --install needs the version the user said Yes to (no network: it must refuse before any download)
    env = dict(os.environ, APPDATA=os.path.join(tmp, "cli"), NO_PROXY="", no_proxy="")
    for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        env[name] = "http://127.0.0.1:9"                 # nowhere: the check must answer offline, never reach GitHub
    p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "bridge", "t3lab_update.py"), "--host=" + HOST, "--install"],
                       capture_output=True, text=True, env=env, timeout=60)
    check("--install without --expect: refused, exit 1", p.returncode == 1 and "--expect" in p.stdout, p.stdout + p.stderr)
    p = subprocess.run([sys.executable, "-I", BRIDGE, "update", "--check", "--installed=1.1.0"], capture_output=True, text=True,
                       env=env, timeout=60)
    try:
        data = json.loads(p.stdout)
    except ValueError:
        data = {}
    check("bridge.py update --check: JSON, offline here", p.returncode == 0 and data.get("state") in ("offline", "error")
          and data.get("host") == HOST, p.stdout + p.stderr)

    # 5. the release publishes what HOSTS names
    flows = " ".join(open(f, encoding="utf-8").read() for f in glob.glob(os.path.join(ROOT, ".github", "workflows", "*.yml")))
    for name in u.HOSTS[HOST]["assets"]:
        check("release.yml publishes " + name, re.search(r"gh release (create|upload)[^\n]*" + re.escape(name), flows) is not None)
    check("HOST of this bridge is an update host", HOST in u.HOSTS and u.HOSTS[HOST]["folder"] in SOURCE)

    print("\n{} failure(s)".format(len(FAILED)))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
