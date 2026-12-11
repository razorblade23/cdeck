#!/usr/bin/env python3
"""Throwaway: list Codex skills via `codex app-server` (stdio JSON-RPC, JSONL).

Usage: skills_list.py <cwd> [--raw]
Sends initialize -> initialized -> skills/list. Sends no model prompt.
"""
import json, subprocess, sys, time

cwd = sys.argv[1]
raw = "--raw" in sys.argv
t0 = time.monotonic()
p = subprocess.Popen(["codex", "app-server", "--listen", "stdio://"],
                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                     stderr=subprocess.PIPE, text=True, bufsize=1)

def send(msg):
    p.stdin.write(json.dumps(msg) + "\n"); p.stdin.flush()

def wait_for(req_id):
    for line in p.stdout:
        msg = json.loads(line)
        if msg.get("id") == req_id and ("result" in msg or "error" in msg):
            return msg
        print("  [other]", line.strip()[:200], file=sys.stderr)
    raise SystemExit("app-server closed stdout")

send({"id": 1, "method": "initialize",
      "params": {"clientInfo": {"name": "cdeck-proto", "version": "0.0.1"}}})
init = wait_for(1)
t_init = time.monotonic() - t0
send({"method": "initialized"})
send({"id": 2, "method": "skills/list", "params": {"cwds": [cwd]}})
res = wait_for(2)
t_total = time.monotonic() - t0
p.stdin.close(); p.terminate(); p.wait(5)

print("initialize ->", json.dumps(init)[:600])
print(f"timing: initialize {t_init:.2f}s, total {t_total:.2f}s")
if raw:
    print(json.dumps(res, indent=1)); sys.exit()
if "error" in res:
    print("error", res["error"]); sys.exit(1)
for entry in res["result"]["data"]:
    print("cwd:", entry["cwd"], "errors:", entry["errors"])
    for s in entry["skills"]:
        print(f"  [{s['scope']}] {s['name']} plugin={s.get('pluginId')} enabled={s['enabled']}"
              f" :: {s['description'][:70]}")
