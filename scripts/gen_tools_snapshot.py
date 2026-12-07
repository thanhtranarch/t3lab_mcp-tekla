"""Write bridge/tools_snapshot.json (what the bridge lists while Tekla is closed) from the agent's own registry.

    python -I scripts/gen_tools_snapshot.py           # write it
    python -I scripts/gen_tools_snapshot.py --check   # exit 1 when it is out of date (CI)

Builds the agent for net8.0 (Tekla 2025 packages, no Tekla needed) and runs `T3LabTekla --list-tools`, so the snapshot
is exactly what the agent answers to tools/list. Needs the .NET 8 SDK (dotnet on PATH).
"""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT = os.path.join(ROOT, "src", "T3LabTekla.Agent", "T3LabTekla.Agent.csproj")
DLL = os.path.join(ROOT, "build", "bin", "2025", "Release", "net8.0", "T3LabTekla.dll")
SNAPSHOT = os.path.join(ROOT, "bridge", "tools_snapshot.json")


def main():
    build = subprocess.run(["dotnet", "build", PROJECT, "-c", "Release", "-f", "net8.0", "-p:TeklaVersion=2025", "-nologo", "-v", "q"],
                           capture_output=True, text=True)
    if build.returncode != 0:
        print(build.stdout[-3000:] + build.stderr[-2000:])
        return 2
    out = subprocess.run(["dotnet", DLL, "--list-tools"], capture_output=True, text=True, check=True).stdout
    tools = json.loads(out)["tools"]
    text = json.dumps({"tools": tools}, ensure_ascii=False, indent=2) + "\n"
    if "--check" in sys.argv:
        try:
            with open(SNAPSHOT, encoding="utf-8") as f:
                same = f.read() == text
        except OSError:
            same = False
        print("tools_snapshot.json up to date ({} tools)".format(len(tools)) if same
              else "tools_snapshot.json is stale: run python -I scripts/gen_tools_snapshot.py")
        return 0 if same else 1
    with open(SNAPSHOT, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print("{}: {} tools".format(SNAPSHOT, len(tools)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
