# Review before apply (`dry_run` → `preview_token`) and wire protocol 1

A client (an AI app, or T3Lab Harness) can see what a write would change, show it to the person, and then apply exactly
that, or nothing. Same contract as the Revit MCP (`docs/review-before-apply.md` in t3lab_mcp-revit), with the additions
of the T3Lab Harness design (Appendix K, K.3 and K.4.4): text ids, `preview_fidelity`, `undo_name`, `verify`, and a
fingerprint in place of Revit's change counter.

Code: `src/T3LabTekla.Agent/Preview.cs` (Tekla side), `PreviewTokens.cs` (argument hash, fingerprint, token store, verify;
tested by `tests/preview_test`), `Auth.cs` (wire token), the planners at the end of `ModifyTools` in `Tools.cs`, and
`Rpc.CallTool`. `tests/mock_tekla.py` implements the same contract without Tekla for `tests/smoke_bridge.py`.

## Which tools

`modify_parts` (name, profile, material, class, finish, position; **not** `start` / `end`), `set_user_properties`,
`set_phase`, `delete_objects`. How a client finds out:

- **Per tool:** `inputSchema.properties` lists `dry_run` and `preview_token` (tools/list and `bridge/tools_snapshot.json`).
- **Agent (wire `health`, with the token):** `"capabilities": ["dry_run"]` and
  `"preview": {"token_ttl_s": 900, "fidelity": "computed", "tools": [...]}`. The agent of 1.0.0 has no `capabilities`.
- **MCP `initialize` (bridge):** `capabilities.experimental["t3lab/reviewBeforeApply"]`.

Geometry and creation (`move_objects`, `copy_objects`, `create_*`, `modify_parts` with `start` / `end`) come later, once a
computed plan is shown to match a real run on a copy model. `run_macro` and `save_model` never get a preview. `dry_run` or
`preview_token` sent to them is refused before anything runs (`dry_run_unsupported`, `nothing_ran: true`).

## 1. Preview: the tool's arguments plus `"dry_run": true`

`preview_fidelity: "computed"`: the agent reads the objects and works out the change **without** calling `Insert`,
`Modify`, `Delete`, `SetUserProperty` or `SetPhase`. The Open API has no way to roll back uncommitted edits (the 2023–2026
`Tekla.Structures.Model` references list `CommitChanges` and no discard), so a run-and-roll-back preview is not possible.
What Tekla checks only on a real run (catalog profiles and materials, UDA definitions, numbering) is not known; the
answer's `warnings` say which. A preview is allowed while the user paused AI changes (it changes nothing).

```json
{
  "objects": 1, "properties": ["LOT"],
  "dry_run": true, "tool": "set_user_properties", "preview_fidelity": "computed",
  "changes": [{"id": "1001", "uniqueId": "<GUID>", "category": "beam", "name": "BEAM", "field": "LOT", "before": 1, "after": 2}],
  "changes_total": 1,
  "warnings": [{"message": "Tekla checks UDA names and types only when the change runs ..."}],
  "errors": [],
  "effects": {"created": 0, "modified": 1, "deleted": 0},
  "can_apply": true, "preview_token": "pv1:<64 hex>", "expires_in_s": 900,
  "state_check": "the objects this change touches", "undo_name": "T3Lab: Set user properties", "note": "Nothing was changed. ..."
}
```

- Ids are text (`Identifier.ID`), the GUID is `uniqueId` (ids can change across model sharing; the GUID is stable).
- `field`: the tool's argument name (`name`, `profile`, `depth_offset` ...), the UDA name, `phase`, or `exists`
  (`true → false` for a deleted object). Only changed fields are rows; at most 5000.
- A wrong id or value: `can_apply: false`, `preview_token: null`, one row in `errors`.

## 2. Apply: the same tool, the same arguments, plus `"preview_token"`

The agent reads the objects again and redeems the token. It is single use, lives 15 minutes in the agent's memory (a
restart of the agent or Tekla ends it), and is bound to:

| Bound to | Refused with `reason` |
|---|---|
| a token this agent issued | `unknown_token` |
| single use (applied, or refused once) | `already_used` |
| 15 minutes | `expired` |
| the same tool | `other_tool` |
| the same model (`ModelInfo.ModelPath`, else the model name) | `other_document` |
| the same arguments: SHA-256 of the canonical JSON (keys lower-cased and sorted, nulls, `dry_run`, `preview_token`, `tekla_port` left out) | `arguments_changed` |
| the **fingerprint**: SHA-256 of the model key and the "before" value of every field of every object the call touches | `model_changed` |

The reason words are the Revit agent's (`PreviewTokens.Reason`). The fingerprint sees changes to the touched objects only,
not to others. A refusal is an error result: `{"error_code": "stale_preview", "reason": ..., "nothing_ran": true, ...}`.

Accepted: the plan's edits run, then **one** `Model.CommitChanges("T3Lab: <title>")` (one undo step; the message is
`undo_name`). The answer is the tool's result plus `applied_preview: true`, `preview_fidelity`, `changes`, `warnings`,
`errors`, `effects`, `undo_name` and `verify`:

```json
"verify": {"checked": 1, "matched": 1, "mismatched": [], "mismatched_total": 0, "unread": 0, "outcome": "verified"}
```

Each changed field is read again after the commit and compared with the previewed `after`: `verified`, `partial` (some did
not land, listed in `mismatched`, at most 200), or `not_checked`.

## 3. A write that fails part way

Before: a tool that threw after some `Modify()` calls was not committed, but Tekla kept those edits pending and the next
write's `CommitChanges()` committed them with it. Now every edit goes through `Tk.Do` / `Tk.Edit` (counted), and when a
Write tool fails after an edit the agent commits those edits at once, as their own undo step
(`"T3Lab: <title> (failed part way)"`), and answers `error_code: "partial_write"` with `nothing_ran: false`. If even that
commit fails, the next Write tool first commits them on their own, or refuses with `pending_edits`. The planners check
every id and value before the first edit, so the tools above fail before anything is edited.

## 4. Wire protocol 1 (token)

The agent writes 64 random hex characters to `%APPDATA%\T3LabTekla\auth_token` when it starts (an agent that starts while
the agent of another Tekla version runs keeps the token in the file). Every request line carries it as top-level
`"auth"`. Without it, `health` answers only `app`, `version`, `pid`, `port`, `protocol: 1`, `auth_required: true`,
`authorized: false`, and every other method `{"code": -32001, "error_code": "unauthorized"}`; nothing runs. The bridge
reads the file for every request and tries once more after `unauthorized`.

## 5. The bridge guard

The bridge sends `dry_run` or `preview_token` only to an agent whose live `health` lists `dry_run`. To any other agent (the
1.0.0 agent ignores unknown arguments and would make the change), it answers `dry_run_unsupported` itself and sends
nothing; `dry_run: false` or an empty token is sent as a plain call without them. A preview call goes to one agent with no
fail-over (the token lives in that agent).

## Not verified inside Tekla

CI builds every Tekla version and runs `tests/preview_test` and `tests/smoke_bridge.py`, none with Tekla. NEEDS
VERIFICATION in Tekla:

- that edits of a failed call stay pending and are committed by the next `CommitChanges()` (the reason for section 3);
- that several edits in one `CommitChanges(message)` are one undo step, and whether the undo list shows the message;
- that `ModelInfo.ModelPath` is the model folder, and `SelectModelObject` answers null for a deleted id;
- that `GetUserProperties`, `GetPhase` and the part fields read back what `SetUserProperty`, `SetPhase` and `Modify` wrote
  (the verify check), and the rounding of double UDAs (3 decimals);
- how objects locked by another user of a multi-user model fail (they reach `errors` only as a failed edit today);
- that the default ACL of `%APPDATA%` keeps the token file to the user.
