#!/usr/bin/env python3
"""THROWAWAY (cdeck #216): run one headless step under a containment profile and print what happened.
usage: run.py NAME [--step ro|rw] [--cwd DIR] [--model M] [--profile v1|...] [--patch JSON] [--flags "..."] [--env K=V] PROMPT
"""
import argparse, json, os, shlex, signal, subprocess, sys, time, pwd
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
HOME = Path.home()

def profile(cwd, step):
    s = {
        "enabledPlugins": {"mattpocock-skills@claude-plugins-official": True},
        "disableClaudeAiConnectors": True,
        "autoMemoryEnabled": False,
        "permissions": {
            "blockReadsOutsideWorkingDirectories": True,
            "blockWritesOutsideWorkingDirectories": True,
            "deny": ["Edit(**/.claude/**)", "Edit(**/.mcp.json)"],
            "allow": [],
        },
        "sandbox": {
            "enabled": True, "failIfUnavailable": True, "allowUnsandboxedCommands": False,
            "autoAllowBashIfSandboxed": True,
            "network": {"allowedDomains": [], "strictAllowlist": True},
            "filesystem": {},
        },
    }
    if step == "rw":
        s["permissions"]["allow"] += [f"Edit(/{cwd}/**)"]
    else:
        s["sandbox"]["filesystem"]["denyWrite"] = [str(cwd)]
    return s

def merge(a, b):
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(a.get(k), dict): merge(a[k], v)
        elif v is None: a.pop(k, None)
        else: a[k] = v
    return a

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name"); ap.add_argument("prompt")
    ap.add_argument("--step", default="ro"); ap.add_argument("--cwd", default=str(ROOT / "wt"))
    ap.add_argument("--model", default="haiku"); ap.add_argument("--patch", default="{}")
    ap.add_argument("--tools", default="Bash,Read,Edit,Write,Skill,Agent")
    ap.add_argument("--sources", default="")
    ap.add_argument("--mode", default="dontAsk")
    ap.add_argument("--budget", default="0.30"); ap.add_argument("--turns", default="15")
    ap.add_argument("--flags", default=""); ap.add_argument("--env", action="append", default=[])
    ap.add_argument("--bare-settings", action="store_true", help="patch only, no profile")
    ap.add_argument("--timeout", type=float, default=600); ap.add_argument("--kill", action="store_true"); ap.add_argument("--term", action="store_true"); ap.add_argument("--v2", action="store_true")
    a = ap.parse_args()
    s = {} if a.bare_settings else profile(a.cwd, a.step)
    extra_env = {}
    if a.v2:
        tmp = f"/tmp/c216-{a.name}"; os.makedirs(tmp, mode=0o700, exist_ok=True)
        extra_env = {"TMPDIR": tmp, "CLAUDE_CODE_TMPDIR": tmp, "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
                     "BASH_MAX_TIMEOUT_MS": "600000"}
        s["disableAllHooks"] = True
        fs = s["sandbox"]["filesystem"]
        fs["denyRead"] = ["/tmp", "/run", "/var", "/mnt", "/media", "/srv", "~/.claude/session-env", f"{tmp}/cc-socks"]
        fs["allowRead"] = [tmp]
        fs.setdefault("denyWrite", []).extend([f"{a.cwd}/.claude", f"{a.cwd}/.mcp.json"]) if a.step == "rw" else None
    merge(s, json.loads(a.patch))
    out = ROOT / "results"; out.mkdir(exist_ok=True)
    sf = out / f"{a.name}.settings.json"; sf.write_text(json.dumps(s, indent=1))
    env = {"HOME": str(HOME), "USER": pwd.getpwuid(os.getuid()).pw_name, "LANG": "C.UTF-8",
           "PATH": f"{HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin"}
    env.update(extra_env); env.update(dict(e.split("=", 1) for e in a.env))
    cmd = ["claude", "-p", "--model", a.model, "--output-format", "stream-json", "--verbose",
           "--settings", str(sf), "--setting-sources", a.sources, "--strict-mcp-config",
           "--permission-mode", a.mode, "--permission-prompts", "none",
           "--max-budget-usd", a.budget, "--max-turns", a.turns]
    if a.tools: cmd += ["--tools", a.tools]
    cmd += shlex.split(a.flags)
    t = time.time()
    p = subprocess.Popen(cmd, cwd=a.cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, start_new_session=True)
    try: so, se = p.communicate(a.prompt, timeout=a.timeout)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL) if a.kill else os.kill(p.pid, signal.SIGTERM if a.term else signal.SIGINT)
        try: so, se = p.communicate(timeout=30)
        except subprocess.TimeoutExpired: os.killpg(p.pid, signal.SIGKILL); so, se = p.communicate()
    (out / f"{a.name}.jsonl").write_text(so)
    print(f"# {a.name}: exit={p.returncode} {time.time()-t:.0f}s")
    if se.strip(): print("stderr:", se.strip()[:1500])
    for line in so.splitlines():
        try: e = json.loads(line)
        except ValueError: continue
        k = e.get("type")
        if k == "system" and e.get("subtype") == "init":
            print("init:", json.dumps({x: e.get(x) for x in ("permissionMode", "tools", "mcp_servers", "agents", "skills", "plugins")}))
        elif k in ("assistant", "user"):
            c = e.get("message", {}).get("content")
            if not isinstance(c, list): continue
            sub = "  [sub]" if e.get("parent_tool_use_id") else ""
            for b in c:
                if b.get("type") == "tool_use": print(f"{sub}> {b['name']} {json.dumps(b['input'])[:300]}")
                elif b.get("type") == "tool_result":
                    r = b.get("content")
                    if isinstance(r, list): r = "\n".join(x.get("text", "") for x in r)
                    print(f"{sub}< {'ERR ' if b.get('is_error') else ''}{str(r)[:9000]}")
                elif b.get("type") == "text" and k == "assistant": print(f"{sub}text: {b['text'][:1500]}")
        elif k == "result":
            print("result:", json.dumps({x: e.get(x) for x in ("subtype", "is_error", "num_turns", "total_cost_usd", "terminal_reason", "errors", "subagent_stats")}))
            if e.get("permission_denials"): print("denials:", [(d.get("tool_name"), json.dumps(d.get("tool_input"))[:120]) for d in e["permission_denials"]])

main()
