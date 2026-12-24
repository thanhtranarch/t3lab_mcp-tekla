# AGENTS.md — T3Lab Tekla MCP

**This repository moved to [t3lab_mcp](https://github.com/thanhtranarch/t3lab_mcp) (`hosts/tekla`): change the code there, not here.** Only the last release
(`.github/workflows/last-release.yml`) is kept here, for copies up to 1.2.4 that still ask this repository for updates.

| Part | Path | Notes |
|---|---|---|
| Agent (`T3LabTekla.exe`) | `src/T3LabTekla.Agent/` | .NET Framework 4.8, Tekla Open API from NuGet, one build per Tekla version: `dotnet build src/T3LabTekla.Agent -c Release -p:TeklaVersion=<2023\|2024\|2025\|2026>`. A process next to Tekla (the Open API is out of process): TCP 127.0.0.1:48930-48938, one JSON object per line (same wire as the Revit / CAD / SketchUp MCPs). Exits when Tekla closes. |
| Fair queue | `src/T3LabTekla.Agent/Conductor.cs` | Same file as `Conductor.cs` in t3lab_mcp-revit / t3lab_mcp-cad but for the namespace. Test: `dotnet run --project tests/conductor_test`. |
| Tools | `src/T3LabTekla.Agent/Tools.cs`, `Tk.cs` | `Registry.Add(name, title, kind, description, schema, handler)`. mm and degrees; objects by Tekla id. A Write tool ends with one `Model.CommitChanges(message)`; every edit goes through `Tk.Do` / `Tk.Edit` (counted), so a tool that fails after an edit has those edits committed at once (`partial_write`), never with a later call. |
| Review before apply | `Preview.cs`, `PreviewTokens.cs` + `tests/preview_test`, `docs/review-before-apply.md` | `Registry.AddPlanned(...)`: the planner reads the objects and returns a `Plan` (fields before / after, warnings, `Execute`). `dry_run` = computed preview + `preview_token`; apply = token checked against tool, argument hash, model and fingerprint of the touched objects. |
| Wire protocol 1 | `Auth.cs` | Token in `%APPDATA%\T3LabTekla\auth_token`, top-level `auth` on every request line; the bridge reads it. |
| Bridge (MCP stdio) | `bridge/t3lab_tekla_bridge.py` | Standard library only, Python 3.8+, runs with `-I`. Starts the installed agents (`%APPDATA%\T3LabTekla\agent\<version>\T3LabTekla.exe`) when none answers a tool call. `t3lab_narrate` and `agent_cursors` are bridge tools (no bar inside Tekla). |
| Agent Bar | `bridge/t3lab_agent_bar.py`, `bridge/t3lab_mcp_settings.py` + `tests/test_settings.py` | Same file in all five T3Lab MCP repos. Pause / Resume Tekla = `%APPDATA%\T3LabTekla\paused` (the agent refuses Write tools). |
| Mock | `tests/mock_tekla.py` | The agent's wire and rules without Tekla, for `tests/smoke_bridge.py`. |

Rules:
- After adding or changing a tool: `python -I scripts/gen_tools_snapshot.py` (runs the net8.0 build with `--list-tools`; needs the .NET 8 SDK).
- Gates (CI): build 2023-2026 with `-warnaserror`, `dotnet run --project tests/conductor_test`, `dotnet run --project tests/preview_test`, `python -I scripts/gen_tools_snapshot.py --check`, `python -I tests/smoke_bridge.py`, `python -I tests/test_register.py`, `python -I tests/test_settings.py`, `python scripts/package.py`.
- A schema string must not contain `'` or `"` inside a description (`Json.Schema` turns `'` into `"`).
- Error codes: `tekla_busy`, `paused_by_user`, `stale_preview`, `dry_run_unsupported`, `partial_write`, `pending_edits` (agent); `unauthorized` (agent JSON-RPC error and bridge); `tier_denied`, `tool_denied`, `tekla_not_running`, `timeout`, `bridge_error`, `dry_run_unsupported` (bridge). Keep them stable.
- Never add `dry_run` / `preview_token` handling that edits the model: a planner reads only; `Rpc` refuses a dry run that counted an edit. The bridge passes them only to an agent whose health lists `dry_run`.
- `bridge/t3lab-host.json` is the host descriptor T3Lab Harness reads (ports, health app, data folder, server name, `--agent` / `--lane` variables, execute tools). It ships in the release zip and next to `bridge.py`. Change it with the bridge constants it mirrors: `python -I tests/test_host_descriptor.py` (CI) checks they match. `tests/test_host_descriptor.py` is the same file in all five repos.
- Show on model (Agent Cursors for Tekla, docs §8): `ShowOnModel.cs` (Tekla API) + `ShowOnModelPlan.cs` (pure, tested in `tests/preview_test`) colour what a committed Write step created / changed and clear after 3.5 s; off while `%APPDATA%\T3LabTekla\show_on_model.off` exists.
- Shared across the T3Lab MCPs (change together): `tests/test_cursor_layout.py` + `tests/cursor_layout_cases.json`, the activity block in the bridge (only `HOST` differs), `bridge/t3lab_agent_bar.py`, `bridge/t3lab_mcp_settings.py` + `tests/test_settings.py`, `docs/agent-cursors-ui.md`, the CLI words, the version (1.2.4 for every T3Lab MCP).
- Nothing here is verified inside Tekla Structures by CI. Say "NEEDS VERIFICATION in Tekla" for behaviour you could not run.
