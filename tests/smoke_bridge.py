"""Smoke test: bridge/t3lab_tekla_bridge.py against tests/mock_tekla.py (the agent's wire and rules, no Tekla).

    python -I tests/smoke_bridge.py

1. Tekla down: initialize / ping work, tools/list falls back to the snapshot, a call returns tekla_not_running.
2. Agent up: live tools/list, get_status, an error result, narrate, pause, the activity log, the queue (a call that cannot
   start in time comes back tekla_busy), --tier=read hides and refuses changes, the command line, the Agent Bar --dump.
Ports 49930-49932 and a temporary APPDATA.
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BRIDGE = os.path.join(ROOT, "bridge", "t3lab_tekla_bridge.py")
BAR = os.path.join(ROOT, "bridge", "t3lab_agent_bar.py")
FAKE = os.path.join(ROOT, "tests", "mock_tekla.py")
PORT = 49931
failed = []


def check(label, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + label + ("" if ok else "  -> " + str(detail)[:400]))
    if not ok:
        failed.append(label)


class Client:
    def __init__(self, env, *args):
        self.proc = subprocess.Popen([sys.executable, "-I", BRIDGE] + list(args), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, env=env)
        self.n = 0
        self.lock = threading.Lock()

    def request(self, method, params=None):
        with self.lock:
            self.n += 1
            my = self.n
            msg = {"jsonrpc": "2.0", "id": my, "method": method}
            if params is not None:
                msg["params"] = params
            self.proc.stdin.write((json.dumps(msg) + "\n").encode())
            self.proc.stdin.flush()
            while True:
                reply = json.loads(self.proc.stdout.readline())
                if reply.get("id") == my:
                    return reply

    def init(self, name="claude-ai"):
        r = self.request("initialize", {"protocolVersion": "2025-06-18", "clientInfo": {"name": name, "version": "1"}})
        self.proc.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        self.proc.stdin.flush()
        return r

    def call(self, name, args=None):
        return self.request("tools/call", {"name": name, "arguments": args or {}})["result"]

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(10)


def text(result):
    return result["content"][0]["text"]


def main():
    appdata = tempfile.mkdtemp(prefix="t3lab_tk_")
    env = dict(os.environ, APPDATA=appdata, T3LABTEKLA_PORT_RANGE="49930-49932", T3LABTEKLA_NO_AUTOSTART="1")

    c = Client(env)
    r = c.init()
    check("initialize: server name and version 1.0.0", r["result"]["serverInfo"] == {"name": "t3lab-tekla-mcp", "title": "T3Lab Tekla", "version": "1.0.0"},
          r["result"]["serverInfo"])
    tools = c.request("tools/list")["result"]["tools"]
    check("down: tools/list from the snapshot", any(t["name"] == "create_beam" for t in tools), [t["name"] for t in tools][:5])
    res = c.call("get_status")
    check("down: tekla_not_running", res.get("isError") and json.loads(text(res))["error_code"] == "tekla_not_running", res)
    c.close()

    fake = subprocess.Popen([sys.executable, "-I", FAKE], env=dict(env, T3LABTEKLA_PORT_RANGE="{0}-{0}".format(PORT)), stdout=subprocess.PIPE)
    try:
        line = fake.stdout.readline().decode()
        check("mock Tekla agent starts", str(PORT) in line, line)
        c = Client(env)
        c.init("claude-ai")
        names = [t["name"] for t in c.request("tools/list")["result"]["tools"]]
        check("live tools/list from the agent", "get_status" in names and "run_macro" in names and "list_tekla_instances" in names and "t3lab_narrate" in names, names)
        st = json.loads(text(c.call("get_status")))
        check("get_status runs on the mock model", st.get("model") == "Hall" and st.get("tekla") == "2025.0", st)
        res = c.call("fail")
        check("a ToolError comes back as isError", res.get("isError") and "mock failure" in text(res), res)
        res = c.call("t3lab_narrate", {"goal": "Model a hall", "tasks": ["columns", "beams"], "step": 1})
        check("t3lab_narrate", json.loads(text(res)).get("ok") is True, res)
        res = c.call("list_tekla_instances")
        check("list_tekla_instances", json.loads(text(res))["instances"][0]["app"] == "T3LabTekla", res)
        res = c.call("create_beam", {"start": [0, 0, 0], "end": [6000, 0, 0], "profile": "HEA300"})
        check("create_beam goes through", json.loads(text(res)).get("id") == 1001, res)
        c.call("agent_cursors", {"action": "pause"})
        res = c.call("delete_objects", {"ids": [1001]})
        check("pause: the agent refuses changes (paused_by_user)", json.loads(text(res)).get("error_code") == "paused_by_user", res)
        res = c.call("get_status")
        check("pause: reads still work", not res.get("isError"), res)
        os.remove(os.path.join(appdata, "T3LabTekla", "paused"))

        # the fair queue: a slow call holds Tekla; another client's call with a 1 s deadline is refused, nothing ran
        slow = Client(env)
        slow.init("cursor")
        quick = Client(env, "--queue-wait=1")
        quick.init("codex")
        out = {}
        t = threading.Thread(target=lambda: out.update(slow=slow.call("slow", {"s": 2.5})))
        t.start()
        time.sleep(0.5)
        res = quick.call("move_objects", {"ids": [1], "vector": [0, 0, 100]})
        t.join()
        body = json.loads(text(res)) if res.get("isError") else {}
        check("busy: a call that cannot start in time gets tekla_busy", body.get("error_code") == "tekla_busy" and body.get("nothing_ran") is True, res)
        check("busy: says who holds Tekla", (body.get("running") or {}).get("agent") == "Cursor", body)
        check("the slow call still finishes", json.loads(text(out["slow"])).get("slept") == 2.5, out)
        slow.close()
        quick.close()

        ro = Client(env, "--tier=read")
        ro.init()
        names = [t["name"] for t in ro.request("tools/list")["result"]["tools"]]
        check("--tier=read hides changes", "get_status" in names and "create_beam" not in names and "run_macro" not in names)
        res = ro.call("delete_objects", {"ids": [1]})
        check("--tier=read refuses before Tekla", json.loads(text(res)).get("error_code") == "tier_denied", res)
        ro.close()
        c.close()

        act = os.path.join(appdata, "T3LabTekla", "activity.jsonl")
        lines = [json.loads(x) for x in open(act, encoding="utf-8")]
        check("activity: a start and an end line per call", sum(1 for x in lines if x["phase"] == "start") == sum(1 for x in lines if x["phase"] == "end")
              and len(lines) >= 10, len(lines))
        check("activity: no argument values", all("arguments" not in x and "x" not in x for x in lines))
        ends = [x for x in lines if x["phase"] == "end"]
        check("activity: kinds and outcomes", any(x["tool"] == "fail" and x["ok"] is False for x in ends) and
              any(x["tool"] == "delete_objects" and x["kind"] == "delete" and x["error_code"] == "tier_denied" for x in ends), ends[-3:])

        # a file in the background: create_report writes a file (the mock answers ok)
        cli = subprocess.run([sys.executable, "-I", BRIDGE, "call", "create_report", "--template=Part_list", "--file=C:/out/parts.xsr"], env=env, capture_output=True, text=True)
        check("CLI call: exit 0", cli.returncode == 0, cli.stdout + cli.stderr)
        cli = subprocess.run([sys.executable, "-I", BRIDGE, "call", "fail"], env=env, capture_output=True, text=True)
        check("CLI call: exit 1 on a tool error", cli.returncode == 1, cli.stdout + cli.stderr)
        dump = subprocess.run([sys.executable, "-I", BAR, "--dump"], env=env, capture_output=True, text=True)
        view = json.loads(dump.stdout)
        check("Agent Bar: every step of Tekla in RECENT", len(view["recent"]) >= 10 and view["hosts"] == ["Tekla"], (len(view["recent"]), view["hosts"]))
        check("Agent Bar: the exported file in FILES, background", any(f["name"] == "parts.xsr" and f["background"] for f in view["files"]), view["files"])
        status = subprocess.run([sys.executable, "-I", BRIDGE, "status"], env=env, capture_output=True, text=True)
        check("CLI status: exit 0 with Tekla up", status.returncode == 0 and json.loads(status.stdout)["tekla_running"], status.stdout)
    finally:
        fake.kill()
    print("ALL PASS" if not failed else "{} FAILED".format(len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
