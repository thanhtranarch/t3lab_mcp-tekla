"""A stand-in for T3LabTekla.exe (the agent) on the same wire, for tests/smoke_bridge.py: no Tekla, no .NET.

    T3LABTEKLA_PORT_RANGE=49931-49931 python -I tests/mock_tekla.py

health / tools/list (the shipped snapshot + the test tools fail, slow) / tools/call with the agent's rules that the
bridge relies on: one call at a time, a call that cannot start within queue_wait_s answers tekla_busy (nothing_ran),
write tools answer paused_by_user while %APPDATA%/T3LabTekla/paused exists. Prints "listening <port>" when ready.

Wire protocol 1 (Auth.cs): writes a token to %APPDATA%/T3LabTekla/auth_token and refuses requests without it. Review
before apply (Preview.cs) for set_user_properties and delete_objects on a small in-memory model: dry_run answers a computed
preview and a pv1: token bound to the tool, the argument hash (canonical(), the same hash as ArgsHash.cs) and the
fingerprint of the touched objects; the apply redeems it once. T3LABTEKLA_MOCK_OLD=1: an agent of version 1.0.0
(protocol 0, no capabilities, no token) that ignores dry_run and writes: what the bridge guard must protect against.
"""
import hashlib
import json
import os
import secrets
import socket
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = int(os.environ.get("T3LABTEKLA_PORT_RANGE", "49931-49931").split("-")[0])
DATA = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "T3LabTekla")
PAUSE = os.path.join(DATA, "paused")
OLD = os.environ.get("T3LABTEKLA_MOCK_OLD") == "1"
TOKEN = None if OLD else secrets.token_hex(32)
with open(os.path.join(ROOT, "bridge", "tools_snapshot.json"), encoding="utf-8") as f:
    TOOLS = json.load(f)["tools"]
TOOLS += [
    {"name": "fail", "title": "Fail", "description": "Test: always fails.", "inputSchema": {"type": "object", "properties": {}},
     "annotations": {"readOnlyHint": True}},
    {"name": "slow", "title": "Slow", "description": "Test: holds Tekla for s seconds.",
     "inputSchema": {"type": "object", "properties": {"s": {"type": "number"}}}, "annotations": {"readOnlyHint": True}},
]
READ_ONLY = {t["name"] for t in TOOLS if (t.get("annotations") or {}).get("readOnlyHint")}
PREVIEW = {t["name"] for t in TOOLS if "preview_token" in ((t.get("inputSchema") or {}).get("properties") or {})}
MODEL = {"objects": {1001: {"guid": "g-1001", "udas": {"LOT": 1}}, 1002: {"guid": "g-1002", "udas": {}}}, "writes": 0}
TOKENS = {}     # token -> (tool, args hash, fingerprint, expires)
SPENT = set()
SLOT = threading.Lock()
HOLDER = {}
LABELS = (("claude", "Claude"), ("cursor", "Cursor"), ("codex", "Codex"))


def label(client):
    name = ((client or {}).get("name") or "ai").lower()
    return next((v for k, v in LABELS if k in name), name)


def text(body, error=False):
    r = {"content": [{"type": "text", "text": body if isinstance(body, str) else json.dumps(body)}]}
    if error:
        r["isError"] = True
    return r


def canonical(value, top=True):
    """ArgsHash.Canonical: keys lower-cased and sorted, nulls (and at the top dry_run, preview_token, tekla_port) left out,
    whole numbers without .0."""
    if isinstance(value, dict):
        items = {k.lower(): v for k, v in value.items() if v is not None and not (top and k.lower() in ("dry_run", "preview_token", "tekla_port"))}
        return "{" + ",".join(json.dumps(k) + ":" + canonical(items[k], False) for k in sorted(items)) + "}"
    if isinstance(value, list):
        return "[" + ",".join(canonical(v, False) for v in value) + "]"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value == int(value):
        return str(int(value))
    if isinstance(value, (int, float)):
        return repr(value)
    if value is None:
        return "null"
    return json.dumps(value, ensure_ascii=False)


def args_hash(args):
    return hashlib.sha256(canonical(args).encode("utf-8")).hexdigest()


def truthy(v):
    return v is True or (v not in (None, False) and str(v).strip().lower() not in ("false", "0", "no", "off", ""))


def plan(name, args):
    """(rows over every touched field, result, execute) as the agent's planners; raises ValueError for a wrong id."""
    ids = [int(i) for i in args.get("ids") or []]
    for i in ids:
        if i not in MODEL["objects"]:
            raise ValueError("No object with id {} in the model (query_objects lists them).".format(i))
    rows = []
    if name == "set_user_properties":
        props = args.get("properties") or {}
        for i in ids:
            for k, v in props.items():
                rows.append({"id": str(i), "uniqueId": MODEL["objects"][i]["guid"], "category": "beam", "name": "BEAM", "field": k,
                             "before": MODEL["objects"][i]["udas"].get(k), "after": v})

        def execute():
            for i in ids:
                MODEL["objects"][i]["udas"].update(props)
            MODEL["writes"] += 1
            return {"objects": len(ids), "properties": list(props)}
        return rows, {"objects": len(ids), "properties": list(props)}, execute
    if name == "delete_objects":
        for i in ids:
            rows.append({"id": str(i), "uniqueId": MODEL["objects"][i]["guid"], "category": "beam", "name": "BEAM", "field": "exists",
                         "before": True, "after": False})

        def execute():
            for i in ids:
                MODEL["objects"].pop(i, None)
            MODEL["writes"] += 1
            return {"deleted": len(ids)}
        return rows, {"deleted": len(ids)}, execute
    raise ValueError("the mock has no planner for " + name)


def fingerprint(rows):
    return hashlib.sha256("\n".join(sorted(r["id"] + "/" + r["uniqueId"] + "|" + r["field"] + "|" + canonical(r["before"], False)
                                           for r in rows)).encode()).hexdigest()


def coded(code, message, nothing_ran=True, **extra):
    body = {"error_code": code, "message": message, "retryable": code == "stale_preview", "nothing_ran": nothing_ran}
    body.update(extra)
    return text(body, True)


def preview_call(name, args):
    dry = truthy(args.get("dry_run"))
    token = None if dry else args.get("preview_token")
    if not dry and not token:
        rows, result, execute = plan(name, args)
        return text(execute())
    if dry:
        try:
            rows, result, _ = plan(name, args)
        except ValueError as ex:
            return text({"dry_run": True, "tool": name, "preview_fidelity": "computed", "changes": [], "changes_total": 0, "warnings": [],
                         "errors": [{"id": None, "field": None, "message": str(ex)}], "can_apply": False, "preview_token": None})
        tok = "pv1:" + secrets.token_hex(32)
        TOKENS[tok] = (name, args_hash(args), fingerprint(rows), time.time() + 900)
        changed = [r for r in rows if canonical(r["before"], False) != canonical(r["after"], False)]
        answer = dict(result, dry_run=True, tool=name, preview_fidelity="computed", changes=changed, changes_total=len(changed),
                      warnings=[], errors=[], can_apply=True, preview_token=tok, expires_in_s=900,
                      effects={"created": 0, "modified": len({r["id"] for r in changed if r["field"] != "exists"}),
                               "deleted": len({r["id"] for r in changed if r["field"] == "exists"})},
                      undo_name="T3Lab: " + name)
        return text(answer)
    ticket = TOKENS.pop(token, None)
    try:
        rows, result, execute = plan(name, args)
        state = fingerprint(rows)
    except ValueError:
        rows, state = None, "unreadable"
    reason = None
    if ticket is None:
        reason = "already_used" if token in SPENT else "unknown_token"
    elif time.time() > ticket[3]:
        reason = "expired"
    elif ticket[0] != name:
        reason = "other_tool"
    elif ticket[1] != args_hash(args):
        reason = "arguments_changed"
    elif ticket[2] != state:
        reason = "model_changed"
    SPENT.add(token)
    if reason:
        return coded("stale_preview", "Refused: {}. Nothing was changed.".format(reason), reason=reason)
    changed = [r for r in rows if canonical(r["before"], False) != canonical(r["after"], False)]
    answer = dict(execute(), applied_preview=True, tool=name, preview_fidelity="computed", changes=changed, changes_total=len(changed),
                  warnings=[], errors=[], undo_name="T3Lab: " + name,
                  verify={"checked": len(changed), "matched": len(changed), "mismatched": [], "outcome": "verified" if changed else "not_checked"})
    return text(answer)


def call(params):
    name, args = params.get("name"), params.get("arguments") or {}
    if name not in {t["name"] for t in TOOLS}:
        return text("Unknown tool '{}'.".format(name), True)
    wants = truthy(args.get("dry_run")) or bool(args.get("preview_token"))
    if not OLD and name not in READ_ONLY and wants and name not in PREVIEW:
        return coded("dry_run_unsupported", "{} has no review before apply. Nothing was run.".format(name))
    if name not in READ_ONLY and os.path.exists(PAUSE) and not (name in PREVIEW and truthy(args.get("dry_run")) and not OLD):
        return text({"error_code": "paused_by_user", "message": "Paused.", "retryable": True, "nothing_ran": True}, True)
    wait = float(params.get("queue_wait_s") or 60)
    if not SLOT.acquire(timeout=wait):
        return text({"error_code": "tekla_busy", "message": "Busy.", "retryable": True, "nothing_ran": True, "retry_after_s": 5,
                     "running": {"agent": HOLDER.get("agent"), "tool": HOLDER.get("tool")}}, True)
    try:
        HOLDER.update(agent=label(params.get("client")), tool=name)
        if name == "get_status":
            return text({"tekla": "2025.0", "model": "Hall", "model_path": "C:/TeklaStructuresModels/Hall", "agent": "1.1.0",
                         "writes": MODEL["writes"], "udas": {str(k): v["udas"] for k, v in MODEL["objects"].items()}})
        if name == "fail":
            return text("mock failure", True)
        if name == "slow":
            time.sleep(float(args.get("s") or 1))
            return text({"slept": args.get("s")})
        if name in PREVIEW and name in ("set_user_properties", "delete_objects") and set(args.get("ids") or []) <= set(MODEL["objects"]):
            if OLD:      # 1.0.0: dry_run and preview_token are unknown arguments, ignored: the change is made
                return text(plan(name, args)[2]())
            return preview_call(name, args)
        if name == "create_beam":
            return text({"id": 1001, "type": "beam", "start": args.get("start"), "end": args.get("end")})
        return text({"ok": True, "tool": name})
    finally:
        HOLDER.clear()
        SLOT.release()


def serve(conn):
    with conn:
        f = conn.makefile("rwb")
        for line in f:
            req = json.loads(line)
            method = req.get("method")
            authorized = OLD or req.get("auth") == TOKEN
            if method == "health" and OLD:
                result = {"app": "T3LabTekla", "version": "1.0.0", "pid": os.getpid(), "port": PORT, "tekla": "2025.0",
                          "model": "Hall", "connected": True}
            elif method == "health" and not authorized:
                result = {"app": "T3LabTekla", "version": "1.1.0", "pid": os.getpid(), "port": PORT, "protocol": 1,
                          "auth_required": True, "authorized": False}
            elif method == "health":
                result = {"app": "T3LabTekla", "version": "1.1.0", "pid": os.getpid(), "port": PORT, "protocol": 1, "auth_required": True,
                          "authorized": True, "tekla": "2025.0", "model": "Hall", "connected": True, "capabilities": ["dry_run"],
                          "preview": {"token_ttl_s": 900, "fidelity": "computed", "tools": sorted(PREVIEW)}}
            elif not authorized:
                f.write((json.dumps({"id": req.get("id"), "error": {"code": -32001, "error_code": "unauthorized",
                                                                     "message": "auth token missing"}}) + "\n").encode())
                f.flush()
                continue
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                result = call(req.get("params") or {})
            else:
                f.write((json.dumps({"id": req.get("id"), "error": {"code": -32601, "message": "Unknown method"}}) + "\n").encode())
                f.flush()
                continue
            f.write((json.dumps({"id": req.get("id"), "result": result}) + "\n").encode())
            f.flush()


def main():
    if TOKEN:
        os.makedirs(DATA, exist_ok=True)
        with open(os.path.join(DATA, "auth_token"), "w", encoding="utf-8") as f:
            f.write(TOKEN)
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", PORT))
    srv.listen(8)
    print("listening {}".format(PORT), flush=True)
    while True:
        conn, _ = srv.accept()
        threading.Thread(target=serve, args=(conn,), daemon=True).start()


if __name__ == "__main__":
    main()
