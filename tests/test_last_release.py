"""An installed 1.2.4 updates to this repository's last release (Windows, network): python -I tests/test_last_release.py

The Update button's own code (bridge/t3lab_update.py) installs 1.2.4 from this repository, then 1.3.0 from t3lab_mcp,
with the SHA-256 of last-release.sha256: the files the release here will have. APPDATA is a temporary folder.
"""
import importlib.util
import os
import sys
import tempfile

HOST = "Tekla"
OLD, NEW = "1.2.4", "1.3.0"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APPDATA = os.environ["APPDATA"] = tempfile.mkdtemp(prefix="t3lab_last_")
GITHUB = "https://github.com/thanhtranarch/"


def load(path):
    spec = importlib.util.spec_from_file_location("t3lab_update", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check(ok, text):
    print(("ok    " if ok else "FAIL  ") + text)
    if not ok:
        sys.exit(1)


update = load(os.path.join(ROOT, "bridge", "t3lab_update.py"))
REPO = update.HOSTS[HOST]["repo"]
with open(os.path.join(ROOT, "last-release.sha256"), encoding="ascii") as f:
    SHA = {name: sha for sha, name in (line.split() for line in f if line.strip())}
if HOST == "SketchUp":      # a SketchUp that already has the extension
    plugins = os.path.join(APPDATA, "SketchUp", "SketchUp 2025", "SketchUp", "Plugins")
    os.makedirs(plugins)
    open(os.path.join(plugins, "t3lab_sketchup_mcp.rb"), "w").close()


def install(version, assets):
    result = update.install(HOST, dict(state="update", installable=True, latest=version, tag="v" + version, assets=assets),
                            work=os.path.join(APPDATA, "work"), appdata=APPDATA)
    check(result["ok"] and not result["in_use"], "{} {} installed".format(HOST, version))
    check(update.installed_version(HOST, APPDATA) == version, "its bridge says " + version)


names = update.HOSTS[HOST]["assets"]
old = GITHUB + REPO + "/releases/download/v" + OLD + "/"
install(OLD, {n: dict(url=old + n) for n in names})

# Update looks for these names in the release and refuses a release without them. install.ps1 (Tekla) stays this repository's own.
new = GITHUB + "t3lab_mcp/releases/download/v" + NEW + "/"
assets = {n: dict(url=new + n, sha256=SHA[n]) if n in SHA else dict(url=old + n) for n in names}
install(NEW, assets)

data = os.path.join(APPDATA, update.HOSTS[HOST]["folder"])
after = load(os.path.join(data, "t3lab_update.py"))
check(getattr(after, "REPO", None) == "t3lab_mcp", "from now on Update asks t3lab_mcp")
