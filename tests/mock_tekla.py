"""A stand-in for T3LabTekla.exe (the agent) on the same wire, for tests/smoke_bridge.py: no Tekla, no .NET.

    T3LABTEKLA_PORT_RANGE=49931-49931 python -I tests/mock_tekla.py

health / tools/list (the shipped snapshot + the test tools fail, slow) / tools/call with the agent's rules that the
bridge relies on: one call at a time, a call that cannot start within queue_wait_s answers tekla_busy (nothing_ran),
write tools answer paused_by_user while %APPDATA%/T3LabTekla/paused exists. Prints "listening <port>" when ready.
"""
import json
import os
import socket
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = int(os.environ.get("T3LABTEKLA_PORT_RANGE", "49931-49931").split("-")[0])
PAUSE = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "T3LabTekla", "paused")
with open(os.path.join(ROOT, "bridge", "tools_snapshot.json"), encoding="utf-8") as f:
    TOOLS = json.load(f)["tools"]
TOOLS += [
    {"name": "fail", "title": "Fail", "description": "Test: always fails.", "inputSchema": {"type": "object", "properties": {}},
     "annotations": {"readOnlyHint": True}},
    {"name": "slow", "title": "Slow", "description": "Test: holds Tekla for s seconds.",
     "inputSchema": {"type": "object", "properties": {"s": {"type": "number"}}}, "annotations": {"readOnlyHint": True}},
]
READ_ONLY = {t["name"] for t in TOOLS if (t.get("annotations") or {}).get("readOnlyHint")}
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


def call(params):
    name, args = params.get("name"), params.get("arguments") or {}
    if name not in {t["name"] for t in TOOLS}:
        return text("Unknown tool '{}'.".format(name), True)
    if name not in READ_ONLY and os.path.exists(PAUSE):
        return text({"error_code": "paused_by_user", "message": "Paused.", "retryable": True, "nothing_ran": True}, True)
    wait = float(params.get("queue_wait_s") or 60)
    if not SLOT.acquire(timeout=wait):
        return text({"error_code": "tekla_busy", "message": "Busy.", "retryable": True, "nothing_ran": True, "retry_after_s": 5,
                     "running": {"agent": HOLDER.get("agent"), "tool": HOLDER.get("tool")}}, True)
    try:
        HOLDER.update(agent=label(params.get("client")), tool=name)
        if name == "get_status":
            return text({"tekla": "2025.0", "model": "Hall", "model_path": "C:/TeklaStructuresModels/Hall", "agent": "1.0.0"})
        if name == "fail":
            return text("mock failure", True)
        if name == "slow":
            time.sleep(float(args.get("s") or 1))
            return text({"slept": args.get("s")})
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
            if method == "health":
                result = {"app": "T3LabTekla", "version": "1.0.0", "pid": os.getpid(), "port": PORT, "tekla": "2025.0",
                          "model": "Hall", "connected": True}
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
