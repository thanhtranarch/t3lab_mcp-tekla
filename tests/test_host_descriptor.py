"""bridge/t3lab-host.json (the host descriptor T3Lab Harness reads) matches the bridge and the release.

    python -I tests/test_host_descriptor.py

Same file in all five T3Lab MCP repos. Standard library only; reads the sources, runs nothing.
"""
import ast
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILS = []


def check(ok, what):
    if not ok:
        FAILS.append(what)


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def constants(source):
    """Top-level NAME = literal (and NAME, NAME = literal, literal) of the bridge."""
    out = {}
    for node in ast.parse(source).body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name):
                try:
                    out[target.id] = ast.literal_eval(node.value)
                except ValueError:
                    if isinstance(node.value, ast.Call) and node.value.args and isinstance(node.value.args[-1], ast.Constant):
                        out[target.id] = node.value.args[-1].value   # os.path.join(..., "T3LabRevit")
            elif isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple):
                for t, v in zip(target.elts, node.value.elts):
                    if isinstance(t, ast.Name):
                        try:
                            out[t.id] = ast.literal_eval(v)
                        except ValueError:
                            pass
    return out


bridges = glob.glob(os.path.join(ROOT, "bridge", "t3lab_*_bridge.py"))
check(len(bridges) == 1, "one bridge/t3lab_*_bridge.py, found {}".format(len(bridges)))
source = read("bridge", os.path.basename(bridges[0]))
c = constants(source)
d = json.loads(read("bridge", "t3lab-host.json"))

check(d.get("schema") == 1, "schema is 1")
for key in ("id", "app", "version", "transport", "dataDir", "mcp", "instanceArg", "executeTools"):
    check(key in d, "has " + key)
check(d.get("transport") in ("wire", "mcp"), "transport is wire or mcp")
check(d.get("version") == c.get("BRIDGE_VERSION"), "version = BRIDGE_VERSION ({})".format(c.get("BRIDGE_VERSION")))
check(d.get("app") == c.get("HOST"), "app = HOST ({})".format(c.get("HOST")))
check(d.get("dataDir") == os.path.basename(str(c.get("DATA_DIR"))), "dataDir = DATA_DIR ({})".format(c.get("DATA_DIR")))
check(d.get("instanceArg") == c.get("PIN_ARG"), "instanceArg = PIN_ARG ({})".format(c.get("PIN_ARG")))
check(sorted(d.get("executeTools") or []) == sorted(c.get("EXPERIMENTAL") or []), "executeTools = EXPERIMENTAL ({})".format(c.get("EXPERIMENTAL")))

mcp = d.get("mcp") or {}
check(mcp.get("serverName") == c.get("SERVER_NAME"), "mcp.serverName = SERVER_NAME ({})".format(c.get("SERVER_NAME")))
check(mcp.get("bridge") == "bridge.py", "mcp.bridge is bridge.py (the installed name)")
for key, option in (("agentEnv", "agent"), ("laneEnv", "lane")):
    m = re.search(r'option\("{}", "([A-Z0-9_]+)"\)'.format(option), source)
    check(m is not None and mcp.get(key) == m.group(1), "mcp.{} = the bridge's --{} variable ({})".format(key, option, m and m.group(1)))

wire = d.get("wire")
if d.get("transport") == "wire":
    check(isinstance(wire, dict), "wire is set for transport wire")
    wire = wire or {}
    check((wire.get("portMin"), wire.get("portMax")) == (c.get("PORT_MIN"), c.get("PORT_MAX")),
          "wire ports = PORT_MIN/PORT_MAX ({}-{})".format(c.get("PORT_MIN"), c.get("PORT_MAX")))
    check('info.get("app") != "{}"'.format(wire.get("healthApp")) in source, "wire.healthApp is what the bridge checks in health")
    check(wire.get("protocol") in (0, 1), "wire.protocol is 0 or 1")
    # Protocol 1 = the bridge sends the auth token; whichever change adds auth also moves this field.
    sends_auth = re.search(r"^def auth_token\(", source, re.M) is not None
    check(wire.get("protocol") == (1 if sends_auth else 0),
          "wire.protocol = {} (the bridge {} the auth token)".format(1 if sends_auth else 0, "sends" if sends_auth else "does not send"))
    check(wire.get("tokenFile") in (None, "auth_token"), "wire.tokenFile is auth_token (under dataDir) or null")
    doc = d.get("documentArg")
    check(doc is None or doc == c.get("DOC_PIN"), "documentArg is null or DOC_PIN ({})".format(c.get("DOC_PIN")))
else:
    check(wire is None, "wire is null for transport mcp")
    check(d.get("documentArg") is None, "documentArg is null for transport mcp")

snapshot = json.loads(read("bridge", "tools_snapshot.json"))
names = {t.get("name") for t in (snapshot.get("tools") if isinstance(snapshot, dict) else snapshot)}
for tool in d.get("executeTools") or []:
    check(tool in names, "execute tool {} is in tools_snapshot.json".format(tool))

check("t3lab-host.json" in read("scripts", "package.py"), "scripts/package.py puts t3lab-host.json in the release zip")
installers = [p for p in (os.path.join(ROOT, "install.ps1"), os.path.join(ROOT, "scripts", "install.ps1")) if os.path.isfile(p)]
check(len(installers) == 1, "one install.ps1")
if installers:
    with open(installers[0], encoding="utf-8") as f:
        text = f.read()
    # an installer that copies the whole release folder copies the descriptor too
    check("t3lab-host.json" in text or re.search(r'Copy-Item \(Join-Path \$tmp "T3Lab\w+\\\*"\)', text) is not None,
          "install.ps1 copies t3lab-host.json next to bridge.py")

if FAILS:
    print("FAIL test_host_descriptor:\n  " + "\n  ".join(FAILS))
    sys.exit(1)
print("ok test_host_descriptor ({} {}, {})".format(d["app"], d["transport"], mcp.get("serverName")))
