# T3Lab Tekla MCP

> [!IMPORTANT]
> **This repository moved to [t3lab_mcp](https://github.com/thanhtranarch/t3lab_mcp), folder [`hosts/tekla`](https://github.com/thanhtranarch/t3lab_mcp/tree/main/hosts/tekla).** 1.3.0 is the last
> release here; new versions, issues and pull requests are there. An installed 1.2.4 gets 1.3.0 with its **Update** button.
> New install, every T3Lab MCP at once, in PowerShell:
>
> ```powershell
> irm https://github.com/thanhtranarch/t3lab_mcp/releases/latest/download/install.ps1 | iex
> ```

An MCP server that lets **Claude Desktop, Claude Code, Codex (ChatGPT), Cursor, VS Code Copilot, Gemini CLI, Antigravity,
Windsurf and T3Lab Harness** work with **the model open in Tekla Structures 2023–2026**. **Pause** on the T3Lab Agent Bar
stops every change.

The Tekla Open API runs outside Tekla's process, so there is no add-in: a small agent (`T3LabTekla.exe`, one build per Tekla
version) runs next to Tekla. The bridge starts the right one when an AI app calls its first tool, and the agent exits when Tekla closes.

```
AI app ──stdio MCP──> bridge.py (%APPDATA%\T3LabTekla) ──TCP 127.0.0.1:48930-48938──> T3LabTekla.exe ──Open API──> Tekla Structures
```

| | |
|---|---|
| Supported | Tekla Structures 2023–2026 |
| MCP server | `t3lab-tekla-mcp` |
| Ports | 48930–48938 |
| Data folder | `%APPDATA%\T3LabTekla` |
| Environment variables | `T3LABTEKLA_*` |
| Units | mm, degrees; objects by Tekla id |
| Tools | 27 (23 in the Tekla agent, 4 in the bridge) |

Part of the T3Lab MCP family. All five share one bridge design, MCP Connection, the T3Lab Agent Bar and version 1.2.4:

| App | Repository | How it reaches the app |
|---|---|---|
| Revit 2022–2027 | [t3lab_mcp-revit](https://github.com/thanhtranarch/t3lab_mcp-revit) | add-in |
| AutoCAD and Civil 3D 2022–2027 | [t3lab_mcp-cad](https://github.com/thanhtranarch/t3lab_mcp-cad) | add-in |
| SketchUp 2021–2026 | [t3lab_mcp-sketchup](https://github.com/thanhtranarch/t3lab_mcp-sketchup) | Ruby extension |
| Archicad 25+ | [t3lab_mcp-archicad](https://github.com/thanhtranarch/t3lab_mcp-archicad) | Archicad's JSON API + Tapir |
| Tekla Structures 2023–2026 | **this repository** | agent process (Tekla Open API) |

## What AI apps can do

- **Read:** parts, beams, columns, plates, assemblies, bolts, welds, grids and components (filter by name / profile /
  material / class / phase); the selection; everything about an object; report properties (WEIGHT, LENGTH, ASSEMBLY_POS…); phases; drawings.
- **Model:** beams (also columns, panels, footings), columns, plates, grids, bolts, welds.
- **Edit / delete:** change parts, user-defined attributes (UDAs), phases; move, copy, delete; select objects for you.
- **Files:** save the model, run a report template to a file.
- **Macros:** `run_macro` runs a Tekla macro (tier `experimental` only).

**Review before apply** (`modify_parts` except start / end, `set_user_properties`, `set_phase`, `delete_objects`): call with
`dry_run: true` to get the list of changes (computed from the current values, not run in Tekla: `preview_fidelity: "computed"`)
and a `preview_token`. Call the same tool again with the same arguments plus `preview_token` to apply exactly that, once, with a
check afterwards (`verify`). An object changed after the preview → `stale_preview`. The agent needs a token
(`%APPDATA%\T3LabTekla\auth_token`, wire protocol 1); the bridge never sends `dry_run` to an older agent that does not support it.
Details: [docs/review-before-apply.md](docs/review-before-apply.md).

## Install

**Easiest:** **T3Lab MCP Control › Connect › Tekla Structures** (T3Lab or T3Lab Lite in Revit), or T3Lab Harness.

**With PowerShell** (downloads the latest release, copies it into `%APPDATA%\T3LabTekla`, registers `t3lab-tekla-mcp` with the AI apps):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

Options: `-Source dist\T3LabTekla.zip` (offline) · `-Clients claude-desktop,cursor` (some apps only) · `-NoRegister` · `-Python <path>`.

Nothing goes into Tekla's own folders and Tekla needs no restart. Open a model in Tekla Structures; when an AI app calls its
first tool, the bridge starts the agent of that version (`%APPDATA%\T3LabTekla\agent\<2023|2024|2025|2026>\T3LabTekla.exe`).

Check: `python -I "%APPDATA%\T3LabTekla\bridge.py" status` (exit 0 = Tekla answers).

## Connect AI apps

The installer adds the server `t3lab-tekla-mcp` to every AI app it finds on this PC: Claude Desktop, Claude Code, Codex (ChatGPT), Cursor, VS Code (Copilot), Gemini CLI, Windsurf and Antigravity. It backs up each config file first and leaves other servers alone. Restart each AI app afterwards (Claude Desktop: tray icon › **Quit**, then open it again).

To connect again, check or remove later:

- **MCP Connection › Connect** (see [MCP Connection](#mcp-connection))
- `python -I "%APPDATA%\T3LabTekla\bridge.py" connect [--check [--json]] [--remove] [--clients=a,b] [--dry-run] [--force]`

Any other MCP client: add this entry to its MCP config (**MCP Connection › Connect › Copy config** gives it with the real paths of this PC):

```json
{
  "mcpServers": {
    "t3lab-tekla-mcp": {
      "command": "C:\\path\\to\\python.exe",
      "args": ["-I", "C:\\Users\\<you>\\AppData\\Roaming\\T3LabTekla\\bridge.py"]
    }
  }
}
```

## In Tekla Structures

Tekla has no T3Lab panel: Pause / Resume, Agent Cursors and MCP Connection live on the **T3Lab Agent Bar**
(`python -I "%APPDATA%\T3LabTekla\bridge.py" bar`).

The Agent Bar's footer ends with **MCP Connection** and **Update** (the same Update as the third button of the Revit / AutoCAD
ribbons and the SketchUp toolbar): a newer release on GitHub asks *Update to X.Y.Z? (installed A.B.C)*, and only on **Yes**
downloads it (SHA-256 checked) and installs it for your user in a console window. Nothing newer, no release, or offline:
it restarts the agent `T3LabTekla.exe` and says *You have the latest version (A.B.C).* / *Couldn't check for updates (offline).*
Command line: `bridge.py update` (asks) or `bridge.py update --check`.

| Part | File | Notes |
|---|---|---|
| Agent | `src/T3LabTekla.Agent/` | `T3LabTekla.exe`, .NET Framework 4.8, connects with `new Model()`. TCP 127.0.0.1:48930–48938, one JSON object per line (the same wire as the Revit / CAD / SketchUp MCPs). One mutex per Tekla version. |
| Fair queue | `Conductor.cs` | The same file as the Revit / CAD MCPs: lane person before task / auto, round robin per agent, past `queue_wait_s` → `tekla_busy` (`nothing_ran`). |
| Tools | `Tools.cs`, `Tk.cs`, `Registry.cs` | A new tool: `Registry.Add(...)`, then `python -I scripts/gen_tools_snapshot.py`. A write tool ends with one `Model.CommitChanges()`. |
| Bridge (MCP stdio) | `bridge/t3lab_tekla_bridge.py` | Starts the installed agents when none answers. `t3lab_narrate` and `agent_cursors` are bridge tools. |
| Pause | `%APPDATA%\T3LabTekla\paused` | While it exists the agent refuses write tools. |

## MCP Connection

A small window, the same file in all five T3Lab MCPs (`bridge/t3lab_mcp_settings.py`): a short version of MCP Control in T3Lab Lite. Open it from the **MCP Connection** button of the T3Lab Agent Bar (`bridge.py bar`), or `python -I "%APPDATA%\T3LabTekla\bridge.py" settings`.

| Tab | What it does |
|---|---|
| **Connect** | One row per AI app found on this PC (Claude Desktop + Claude Code are one *Claude* row) with its state: *Connected* (read back from its file), *Update* (old bridge path, missing Python or no `-I`), *Connect*, *Retry* with the reason. *Connect all* · *Remove all* · *Check again* run `register_mcp.py` and read every file again; your own args, env and other servers are kept, each file is backed up first (newest 3 kept). *Details*: each app's config file(s), its state and what the last run wrote there. *Copy config* (*Show* to read it): the `mcpServers` JSON for other AI apps |
| **Settings** | What AI apps may do: *Read only* / *Change* / *Everything* (= `--tier` read · trusted · experimental) · blocked tools (`--deny`) · longest wait for a turn (`--queue-wait`) · audit log · pause AI changes in Tekla Structures (the `paused` file) |

Saved in `%APPDATA%\T3LabTekla\settings.json`. Every AI app that uses Tekla Structures applies it from its next call: no restart. A `--tier` / `--deny` flag or a `T3LABTEKLA_*` variable in one AI app's config still wins for that app. No MCP tool can change these settings, only you: the window, or `bridge.py settings set tier=read deny=a,b queue_wait_s=60 audit=off`. The embeddable Python has no tkinter: there the window opens `settings.json` in Notepad instead.

**Theme** (Settings tab; the T3Lab Agent Bar uses it too): *Auto* follows the app's theme when its add-in reports one; the Tekla agent does not, so Auto draws Night; *Night* or *Paper* picks one (`bridge.py settings set theme=paper`). The colours are T3 Lattice, the design system of T3Lab Harness. On the cursors, orange marks an AI app from outside T3Lab and cyan marks T3Lab Harness; two agents at once never share a colour.

**Windows on ARM**: the agent `T3LabTekla.exe` is built x64, as Tekla Structures is: Windows runs both under emulation. The bridge, MCP Connection and the Agent Bar run on the Python 3 you install, ARM64 included.

## Agent Cursors and the T3Lab Agent Bar

Tekla has no bar of its own: **Agent Cursors for Tekla is the T3Lab Agent Bar** (`B bar`, `B cursors on`, or the
`agent_cursors` tool). It shows each AI app's goal and tasks (`t3lab_narrate`), every step and every file it touched, and has
**Pause / Resume** for Tekla.

**T3Lab Agent Bar** (`python -I "%APPDATA%\T3LabTekla\bridge.py" bar`) is one window for all five T3Lab MCPs on this PC: every step and every file of every AI app, scrollable, filtered by app, with **MCP Connection** and Pause / Resume. It reads `%APPDATA%\T3Lab*\activity.jsonl` (tool names, file names and times; never argument values). Shared design: [`docs/agent-cursors-ui.md`](docs/agent-cursors-ui.md).

## Tools

| Group | Tools |
|---|---|
| State | `get_status`, `list_phases`, `list_drawings` |
| Read | `query_objects` (part, beam, column, plate, assembly, bolt, weld, grid, component; filter by name / profile / material / class / phase), `get_selection`, `get_object_info`, `get_report_properties` (WEIGHT, LENGTH, ASSEMBLY_POS…) |
| Create | `create_beam` (beam, column, panel, footing), `create_column`, `create_plate`, `create_grid`, `create_bolts`, `create_weld` |
| Edit / delete | `modify_parts`, `set_user_properties` (UDAs), `set_phase`, `move_objects`, `copy_objects`, `delete_objects`, `select_objects` |
| Files | `save_model`, `create_report` (a report template to a file) |
| **Macro** | **`run_macro`**: runs a Tekla macro (a .cs file in the macro folders) by name (tier `experimental` only) |
| Bridge | `t3lab_narrate`, `agent_cursors` (status · on · pause), `list_tekla_instances`, `switch_tekla_instance` |

### Example requests

| You say | The AI app uses |
|---|---|
| "How many beams of each profile are in the model?" | `query_objects type=beam` |
| "Total weight of the selected assemblies" | `get_selection` → `get_report_properties WEIGHT` |
| "Add an HEA300 column at grid B-3, 4200 high" | `create_column` |
| "Move these plates 50 mm up" | `move_objects vector=[0,0,50]` |
| "Put the selected parts in phase 2 and save" | `set_phase` → `save_model` |

## Commands: T3Lab Agent Bar, command line, MCP tools

Everything you can do in Tekla Structures also works from a shell (`B` = `python -I "%APPDATA%\T3LabTekla\bridge.py"`) and, except what only you may do, from an AI app over MCP.

| Action | T3Lab Agent Bar | Command line | MCP tool |
|---|---|---|---|
| Start / stop the agent | — (the bridge starts it; it exits with Tekla) | `B status` says whether Tekla answers | — |
| Agent Cursors (the Agent Bar) | `B bar` | `B cursors status\|on\|pause` | `agent_cursors` (status · on · pause) |
| Resume | Resume on the Agent Bar | — (you only) | — (you only) |
| Connect AI apps | MCP Connection › Connect | `B connect [--check [--json]] [--remove]` | — |
| MCP Connection | MCP Connection | `B settings` (window) · `B settings show` · `B settings set tier=read ...` | — (you only) |
| Status | MCP Connection › Details | `B status` | `get_status` |
| Update to the latest version | Update | `B update` (asks) · `B update --check` | — (you only) |
| Any tool | — | `B call <tool> --param=value` | the tool itself |
| Check exported files | — | `B verify <file\|folder> --expect=N` | — |

Turning Agent Cursors off and Resume are yours only: an AI app may not hide its work or lift your Pause.

## Command line (CLI)

```
B help                                                 # every command
B tools beam                                           # tools matching a word
B help create_beam                                     # parameters: type, required, choices
B call query_objects --out=tsv --pick=id,name,profile  # one row per item, readable in Excel / awk
B verify "D:\Export" --ext=xsr,csv --expect=12         # exported files exist, are not empty, have the right format

```

Same path as MCP: tier, audit, queue; Agent Cursors shows "cli". `--port=<n>` picks one Tekla Structures (`B status` lists them). Exit codes: 0 done · 1 the tool or Tekla Structures refused or failed (`error_code`) · 2 wrong command or arguments (nothing ran).

## Several AI apps at once · bridge options

Tekla runs one call at a time. The agent queues calls fairly (`Conductor.cs`, the same file as the Revit / CAD MCPs): a
person chatting goes before autonomous agents, then round robin per agent, so one busy agent does not block the others. A call that cannot start within `queue_wait_s` (default 45 s) does **not** run and returns `{"error_code": "tekla_busy", "nothing_ran": true, "retry_after_s": …, "running": {…}}`, so nothing changes after the AI app has given up.

Add these to the `args` of `t3lab-tekla-mcp` in an AI app's config, or set the variables (own `T3LABTEKLA_` prefix: the `T3LAB_*` variables of T3Lab pyRevit do not affect it):

| Option | Variable | What it does |
|---|---|---|
| `--tier=read` · `trusted` · `experimental` | `T3LABTEKLA_TIER` | `read`: read tools only · `trusted` (default): also tools that change the model or write files · `experimental`: also `run_macro`. A tool above the tier is hidden and refused (`tier_denied`) before it reaches Tekla Structures |
| `--deny=a,b` | `T3LABTEKLA_DENY` | Turn some tools off for this AI app (`tool_denied`) |
| `--agent=<name>` | `T3LABTEKLA_AGENT` | Name shown on Agent Cursors and the Agent Bar (default: the AI app's name) |
| `--lane=person` · `task` · `auto` | `T3LABTEKLA_LANE` | Queue order (autonomous bots: `auto`). Order only, no rights |
| `--queue-wait=45` | `T3LABTEKLA_QUEUE_WAIT_S` | Longest wait for a turn, in seconds |
| `--audit=0` | `T3LABTEKLA_AUDIT=0` | Turn off the log `%APPDATA%\T3LabTekla\audit\<date>.jsonl` (one line per call: agent, tool, ok / error_code, time; never arguments) |

Errors an AI app acts on are JSON `{error_code, message, retryable, nothing_ran, hint}`: `tekla_busy`, `paused_by_user` (agent); `tier_denied`, `tool_denied`, `tekla_not_running`, `timeout`, `bridge_error` (bridge).

## Running beside other T3Lab tools

Every T3Lab MCP can run on the same PC, and T3Lab (pyRevit) too. Nothing is shared but the T3Lab Agent Bar, which reads every `activity.jsonl`; Connect only writes or removes its own server entry.

| | MCP server | Ports | Data folder | Environment variables |
|---|---|---|---|---|
| T3Lab Revit MCP | `t3lab-revit-mcp` | 48910–48918 | `%APPDATA%\T3LabRevit` | `T3LABREVIT_*` |
| T3Lab CAD MCP | `t3lab-cad-mcp` | 48900–48908 | `%APPDATA%\T3LabCAD` | `T3LABCAD_*` |
| T3Lab SketchUp MCP | `t3lab-sketchup-mcp` | 48920–48928 | `%APPDATA%\T3LabSketchUp` | `T3LABSKETCHUP_*` |
| T3Lab Archicad MCP | `t3lab-archicad-mcp` | Archicad's JSON API, 19723–19743 | `%APPDATA%\T3LabArchicad` | `T3LABARCHICAD_*` |
| T3Lab Tekla MCP | `t3lab-tekla-mcp` | 48930–48938 | `%APPDATA%\T3LabTekla` | `T3LABTEKLA_*` |
| T3Lab (pyRevit, t3lab-revit-api) | `t3lab-revit` | 48884–48894 | `%APPDATA%\T3LabAI` | `T3LAB_*` |

## Safety

- The agent listens on `127.0.0.1` only.
- Every change is one Undo step in Tekla Structures (a write tool ends with one `CommitChanges`).
- **Pause** refuses every tool that changes the model or writes files; read tools still run. Only you resume.
- The tier decides what an AI app may do (MCP Connection); `run_macro` needs `experimental`.

- `run_macro` needs the tier `experimental` and an AI app with a person watching.
- The agent ships the Tekla Open API DLLs from NuGet (Trimble): check the Tekla Open API terms before a wide release.

## Build and test

One build per Tekla version (.NET Framework 4.8, Tekla Open API from NuGet):

```bash
dotnet build src/T3LabTekla.Agent -c Release -p:TeklaVersion=2025     # 2023, 2024, 2025, 2026
```

After adding or changing a tool: `python -I scripts/gen_tools_snapshot.py` (runs the net8.0 build with `--list-tools`; needs
the .NET 8 SDK). Package: `python scripts/package.py` → `dist/T3LabTekla.zip`.

Tests (no Tekla needed: `tests/mock_tekla.py` stands in for the agent):

```bash
dotnet run --project tests/conductor_test
dotnet run --project tests/preview_test
python -I scripts/gen_tools_snapshot.py --check
python -I tests/smoke_bridge.py
python -I tests/test_register.py
python -I tests/test_settings.py
```

CI (`.github/workflows/ci.yml`) builds the agent for all four versions with `-warnaserror`. Notes for agents changing the
code: [`AGENTS.md`](AGENTS.md).

## Troubleshooting

| Symptom | What to do |
|---|---|
| The AI app says Tekla Structures is not reachable | Open a model in Tekla Structures 2023–2026. `bridge.py status` starts the installed agents and lists the ones that answer |
| The AI app does not list the server | Quit the AI app fully and open it again (Claude Desktop: tray icon › Quit). `bridge.py connect --check` shows which apps are connected |
| `tekla_busy` | Another AI app is using Tekla Structures (see `running`), or Tekla shows a dialog. Nothing ran; the AI app tries again after `retry_after_s` |
| `paused_by_user` | You paused AI changes: **Resume** on the T3Lab Agent Bar (or MCP Connection › Settings) |
| `tier_denied` / `tool_denied` | The tool is above the tier or blocked: **MCP Connection › Settings**, or the flags in that AI app's config |
| Logs | `%APPDATA%\T3LabTekla\logs\t3labtekla.log` (the agent) |

## Status

**NEEDS VERIFICATION in Tekla Structures:** CI builds the agent for all four versions and runs the bridge against a mock
agent (`tests/mock_tekla.py`), not inside Tekla.

## Version history

| Version | Changes |
|---|---|
| 1.2.0 | Settings renamed **MCP Connection**: one Connect press per AI app, with the app's logo and the result of writing its config; rounded window. The Agent Bar footer has **MCP Connection** and **Update**. **Update** checks GitHub for a newer release and installs it for this user (otherwise reloads the MCP server). Agent Cursors: new cursor look, smoother gestures, labels when zoomed out. |
| 1.2.1 | Agent Cursors bar keeps its buttons when made smaller; titles shown once (caption only); a theme picked in MCP Connection applies and saves at once, and the in-app bars follow it; new T3Lab caption icon; MCP Connection is one layer (cards only). |
| 1.2.2 | The full "Agent Cursors" heading is back beside the T3Lab wordmark in the Agent Bar (Archicad, Tekla) and the SketchUp bar (the AutoCAD palette keeps it in the caption only); the Revit Agent Cursors card has a 1 px edge and a soft shadow again. |
| 1.2.3 | Rounded buttons are drawn smooth (no jagged corners) in MCP Connection and the Agent Bar; new ribbon / toolbar icons in ink + T3Lab orange (Agent Cursors, MCP Connection, Update), light and night sets. |
| 1.2.4 | **Update** works without closing the app: press Update, then reopen the app (AutoCAD: the loader is named after its build, so the new one is copied next to the locked one; Revit: the locked loader is renamed aside). Update remembers the installed build, so a release rebuilt under the same version is offered again. Agent Bar buttons and heading show their icons. |
| 1.1.0 | Default tier `trusted`: `run_macro` now needs tier `experimental` (a tier already saved in MCP Connection is kept). Review before apply (`dry_run` / `preview_token`), wire token, commit on error. Release workflow: a push to `main` no longer replaces the files of a version that is already published (run the workflow by hand for that). |
| 1.0.0 | First release, version 1.0.0 for every T3Lab MCP (Revit, CAD, SketchUp, Archicad, Tekla): Tekla Open API agent (Tekla Structures 2023–2026) with 23 tools, stdio bridge + CLI, fair queue (`tekla_busy`), Pause on the T3Lab Agent Bar, MCP Settings. |

## License

© T3Lab
