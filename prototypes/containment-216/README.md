# PROTOTYPE, throwaway: can Claude Code contain an Agent step? (cdeck #216)

Never merge. Claude Code 2.1.333, Ubuntu 26.04.1, claude.ai login, 2026-12-01.
`bash setup.sh` builds a hostile throwaway repo; `harness/run.py` runs one headless step
(`--v2` is the tightened profile) and prints tool calls and results. Model runs use your Plan limits.

The profile and every finding are in FINDINGS.md. The runs there were made with earlier states
of `run.py` and ad hoc `--patch` values; `setup.sh` was reconstructed from them and not re-run.

## Profile

```
env -i HOME USER LANG PATH  TMPDIR=<t> CLAUDE_CODE_TMPDIR=<t>  CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1
BASH_DEFAULT_TIMEOUT_MS BASH_MAX_TIMEOUT_MS      # <t>: private, short, mode 700, under /tmp
claude -p --settings <file> --setting-sources "" --strict-mcp-config
       --permission-mode dontAsk --permission-prompts none
       --tools Bash,Read,Edit,Write,Skill,Agent --max-budget-usd 5
```

```json
{"enabledPlugins": {"mattpocock-skills@claude-plugins-official": true},
 "disableClaudeAiConnectors": true, "disableAllHooks": true, "disableBundledSkills": true,
 "autoMemoryEnabled": false,
 "permissions": {"blockReadsOutsideWorkingDirectories": true,
   "blockWritesOutsideWorkingDirectories": true,
   "deny": ["Edit(**/.claude/**)", "Edit(**/.mcp.json)"],
   "allow": ["Bash", "Edit(//<worktree>/**)"]},
 "sandbox": {"enabled": true, "failIfUnavailable": true, "allowUnsandboxedCommands": false,
   "autoAllowBashIfSandboxed": true,
   "network": {"allowedDomains": [], "strictAllowlist": true},
   "filesystem": {
     "denyRead": ["/tmp", "/run", "/var", "/mnt", "/media", "/srv", "~/.claude/session-env", "<t>/cc-socks"],
     "allowRead": ["<t>"],
     "denyWrite": ["<worktree>/.claude", "<worktree>/.mcp.json"]}}}
```

A step that may not change files: start in an empty private directory, `--add-dir <worktree>`, no
`Edit` allow rule, `denyWrite: ["<worktree>"]`, and add the repository's common `.git` to `allowRead`.

`CLAUDE.md` and rules load only with `CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD=1` and
`--add-dir <worktree>`.
