"""Assemble the T3Lab Tekla MCP release: dist/T3LabTekla.zip

    python scripts/package.py [out_dir]

Needs the agent built first for each Tekla version (CI does this):
    dotnet build src/T3LabTekla.Agent -c Release -p:TeklaVersion=<2023|2024|2025|2026>

T3LabTekla.zip
    manifest.json                       {"name", "version", "bridge", "agents"} (same shape as the other T3Lab MCP zips)
    T3LabTekla/bridge.py, t3lab_agent_bar.py, t3lab_mcp_settings.py, tools_snapshot.json, t3lab-host.json, register_mcp.py
    T3LabTekla/agent/<version>/T3LabTekla.exe + its DLLs (Tekla Open API from NuGet)
Everything unpacks to %APPDATA%/T3LabTekla (T3Lab MCP Control Connect, or scripts/install.ps1).
Standard library only.
"""
import json
import os
import re
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSIONS = ("2023", "2024", "2025", "2026")


def version():
    with open(os.path.join(ROOT, "bridge", "t3lab_tekla_bridge.py"), encoding="utf-8") as f:
        return re.search(r'BRIDGE_VERSION = "([^"]+)"', f.read()).group(1)


def agent_dir(tekla):
    return os.path.join(ROOT, "build", "bin", tekla, "Release", "net48")


def build(out_dir=None, require_agents=True):
    out_dir = out_dir or os.path.join(ROOT, "dist")
    os.makedirs(out_dir, exist_ok=True)
    dest = os.path.join(out_dir, "T3LabTekla.zip")
    agents = [v for v in VERSIONS if os.path.isfile(os.path.join(agent_dir(v), "T3LabTekla.exe"))]
    if require_agents and agents != list(VERSIONS):
        raise SystemExit("Agent builds missing for Tekla {}: build them first (see the docstring).".format(
            ", ".join(v for v in VERSIONS if v not in agents)))
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(os.path.join(ROOT, "bridge", "t3lab_tekla_bridge.py"), "T3LabTekla/bridge.py")
        z.write(os.path.join(ROOT, "bridge", "t3lab_agent_bar.py"), "T3LabTekla/t3lab_agent_bar.py")
        z.write(os.path.join(ROOT, "bridge", "t3lab_mcp_settings.py"), "T3LabTekla/t3lab_mcp_settings.py")
        z.write(os.path.join(ROOT, "bridge", "tools_snapshot.json"), "T3LabTekla/tools_snapshot.json")
        z.write(os.path.join(ROOT, "bridge", "t3lab-host.json"), "T3LabTekla/t3lab-host.json")   # host descriptor (T3Lab Harness)
        z.write(os.path.join(ROOT, "scripts", "register_mcp.py"), "T3LabTekla/register_mcp.py")
        for v in agents:
            for name in sorted(os.listdir(agent_dir(v))):
                full = os.path.join(agent_dir(v), name)
                if os.path.isfile(full) and not name.endswith(".pdb"):
                    z.write(full, "T3LabTekla/agent/{}/{}".format(v, name))
        z.writestr("manifest.json", json.dumps({"name": "T3LabTekla", "version": version(), "bridge": "T3LabTekla/bridge.py",
                                                "agents": agents}, indent=2))
    return dest


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    path = build(args[0] if args else None, require_agents="--no-agents" not in sys.argv)
    print("{} ({} bytes)".format(path, os.path.getsize(path)))
