#!/bin/sh
# Runs a throwaway cdeck of this worktree with sample data, then the commands given, then stops it
# and deletes its data. It never touches your own cdeck: it has its own port, database,
# configuration and tmux.
#
#   sh scripts/preview.sh '$SHOT $URL/ --out $SHOTS/desk; $SHOT $URL/board --out $SHOTS/board'
#
# The commands run in the directory you call it from, and get:
#   $URL     its address; the API is under $URL/api
#   $SHOT    takes screenshots of a page, with `--out DIRECTORY`
#   $SHOTS   where to put them: .impeccable/shots in the directory you call it from, which git
#            ignores and an Agent's Read tool can open, unlike $TMPDIR
#   $IMPECCABLE_BROWSER   Chromium, for a page that only a press reaches
#   $BLOCKED $PARENT $CHILD $LONG   the numbers of sample Tasks in those states; $URL/runs/1 is a
#            Run waiting At a Gate
#   $URL/workflows has `checked`, a file with a warning of a missing Verify directory
#   $URL/workflows has `polish`, a version 2 file with a Repeat; $URL/runs/4 is a Run of it in
#            its second Pass, with the findings of two of its steps in every state
#   $URL/workflows has `twice`, a file of two Gates with a Step between, for a Run that moves on
#   $NOTED     a Task with Notes of several Categories, one plain, one a `continuation`, and two
#            Superseded: one by a Note, one by a Task
#   $OVERRULE  a Run waiting At the Gate where you overrule two findings of a review
#   not_ready_run   adds the Project Ledger with a Completed Run that is not ready to merge, on a
#            branch with a Worktree, and sets $NOT_READY, its Run, and $NOT_READY_TASK, its Task
#   github_merge   `not_ready_run`, then gives Ledger a GitHub repo of the stand-in `gh`, with an open Pull
#            request whose check never ends, and sets $MERGE_HEAD. The Merge dialog of $URL/runs/$NOT_READY then
#            waits for checks; a press, or `api POST tasks/$NOT_READY_TASK/merge
#            "{\"method\":\"merge\",\"expected_head\":\"$MERGE_HEAD\"}"`, shows the wait under the button
#   unnamed_run   the same Run, of a Workflow whose Merge step names no review and no test step:
#            sets $NOT_READY and $NOT_READY_TASK to a Run that is ready and says so of both
#   $URL/workflows has `looked`, a Repeat with a list in `until` and `last_pass`, and a
#            Merge step with `reviewed` and `tested`
#   $ASSESSED $UNTRIAGED   a Task with an Assessment, and one without; $URL/runs/2 is a Run of an
#            assessed Task whose Escalate kept the Track, and $URL/runs/3 waits At the Gate for a
#            Track change
#   The Sample Project has a Draft of its Kinds, Areas and Tracks from the Session of $DRAFTER: it
#            adds the Kind docs, the Area api and a Track using both, whose Workflow docs-flow does
#            not exist (so it blocks the save), puts small above gated and so moves the waiting
#            Task $MOVED, and rewords the Area ui. `submit_draft REASON` sends it again, replacing it
#   needs_you_ages   adds a Task under Needs you for each thing its time counts from, with a time of
#            minutes, hours or days, one in the future, one unknown and long names to wrap, and two
#            Sessions, in tmux without an Agent
#   desk_verdicts   adds the Project Ledger with a Run of each way the Desk shows a verdict: ready
#            to merge, not ready, not ready and ended by your Answer, and Failed at its Merge step
#   run_states   adds a Run in each state its page shows something else for, and sets the numbers of
#            their pages: $ASKING (long questions) $ASKING_SHORT (its second Pass) $ASKING_COMBINE
#            $GATE_MANY (long Answers, after a timeline) $FAILED (with limits) $FAILED_ACCEPT
#            $PARENT_CANCELLED (many Child Runs, one of them $CANCELLED_CHILD) $CANCELLED $RUNNING (can be steered) $COMPLETED
#            $QUEUED (waits for a free place) $AT_JOIN
#            and of a Merge step that resolves a Conflict: $MERGE_RUNNING $MERGE_MERGED
#            $MERGE_UNTESTED (Skipped) $MERGE_FAILED, and of a branch that moved since the tests:
#            $MERGE_MOVED (Failed, its Retry goes back to them) $MERGE_RETESTED (after such a Retry)
#   parent_runs   adds two Parent Tasks whose Child Runs finished: $JOINED_PARENT, whose Run is At a
#            Join with a Child Run in each of several states, and $WORKED_PARENT, with no Run of its own
#   priorities   runs `run_states` and `parent_runs`, gives the Track small the Priority High, and
#            sets a Priority on two Tasks: $URGENT, whose Run is Queued, and $PARENT_LOW, whose
#            Child Task $CHILD_LOW has a Queued Run. $NORMAL has a Queued Run of Priority Normal,
#            $ASSESSED its Track's and $UNTRIAGED none
#   live_session   adds the Task $LIVE with a live Session in Ready, of a stand-in Agent that reports
#            through cdeck's own hook: a prompt typed into it, as Continue fresh does, begins a turn,
#            which ends once you call `reply TEXT`, with that reply. `/clear` begins a new
#            conversation. `context PERCENT` has it report its Context use, with a model and plan
#            limits, as Claude Code's status line does, and `context ''` that it is unknown
#   intake_samples   adds the Project Garden, with a GitHub repo of a stand-in `gh` and a Triage
#            Workflow, and in its Intake: two Issues with their authors ($ISSUE, with Comments, and
#            $GHOST, of a deleted account), a finding's Task ($FINDING), an Agent's Task ($BY_AGENT),
#            a Parent Task with Child Tasks ($SPEC, one of them $PART), a long title ($WORDY), and
#            one Task in Later so the Board isn't bare. `issue_body N TEXT` then rewrites an Issue
#            on the stand-in GitHub, and `issue_close N` closes it. `issue_slow N` has the next
#            read of that Issue take 25 s, to see a Task that is being taken on, and `issue_fail N
#            TEXT` has every later read of it fail with TEXT, to see why a Task was not taken on.
#            `github_down` makes every read of the stand-in GitHub fail until `github_up`
#   merge_sample   adds the Project Orchard, with a GitHub repo of the stand-in `gh`, a bare
#            `origin` and a Task ($MERGE) whose Worktree branch ($MERGE_HEAD) can be merged. The
#            stand-in opens and merges its Pull request, by moving `main` of $MERGE_ORIGIN
#   suggestions   adds a Run At the Gate of each suggestion of Triage, and sets the numbers of
#            their pages: $SUGGEST_ONE (a duplicate of one Task) $SUGGEST_MANY (of several, with
#            long titles) $SUGGEST_DONE (already done) $SUGGEST_NOT_WORTH $SUGGEST_BLOCKED
#            $SUGGEST_PARENT (a duplicate with an open Child Task, so accepting asks about it).
#            $CLOSED_TASK is the number of a Task in Done that accepting a suggestion closed
#   queued_run     Dispatches the blocked Task $BLOCKED, so that its Run is Queued until the blocker
#            is gone
#   idea_sample    adds an Idea of the Sample Project to the Inbox
#   api METHOD PATH [JSON]   calls the API: api POST tasks/$LONG/labels '{"name":"bug"}'
#
# With PREVIEW_SAMPLES=0 it starts an empty cdeck, with no sample data or Workflow files, for a
# caller that seeds its own (website/media/make.sh). Only $URL, $SHOT, $SHOTS,
# $IMPECCABLE_BROWSER and `api` are then given.
#
# It needs `uv sync` in backend. The pages also need `npm ci && npm run build` in frontend, again
# after each change.
set -eu
[ $# -eq 1 ] || { echo "usage: sh scripts/preview.sh 'COMMANDS'" >&2; exit 2; }
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PY="$ROOT/backend/.venv/bin/python"
[ -x "$ROOT/backend/.venv/bin/cdeck" ] || { echo "Run 'uv sync' in $ROOT/backend first." >&2; exit 1; }
[ -d "$ROOT/frontend/dist" ] || echo "No frontend/dist: the API works, but there are no pages." >&2

S=$(mktemp -d "${TMPDIR:-/tmp}/cdeck-preview.XXXXXX")
P=
stop() {
  [ -z "$P" ] || { kill "$P" 2>/dev/null || true; wait "$P" 2>/dev/null || true; }
  [ ! -d "$S/tmux" ] || env -u TMUX TMUX_TMPDIR="$S/tmux" tmux kill-server 2>/dev/null || true
  rm -rf "$S"
}
trap stop EXIT
trap 'exit 130' INT TERM

mkdir -p "$S/config/cdeck/workflows" "$S/data" "$S/state" "$S/tmux" "$S/project"
unset TMUX CDECK_SESSION_TASK
export XDG_CONFIG_HOME="$S/config" XDG_DATA_HOME="$S/data" XDG_STATE_HOME="$S/state" TMUX_TMPDIR="$S/tmux"
export PYTHONDONTWRITEBYTECODE=1
# A free port, so that previews in several worktrees can run at once.
CDECK_PORT=$("$PY" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
export CDECK_PORT CDECK_HOST=127.0.0.1 CDECK_DATABASE_URL="sqlite:///$S/cdeck.db"
export CDECK_FRONTEND_DIST="$ROOT/frontend/dist" CDECK_BACKUP_ENABLED=false
export CDECK_SYNC_TIMER_ENABLED=false CDECK_HANDOFF_SUMMARY=${CDECK_HANDOFF_SUMMARY:-false}
export URL="http://127.0.0.1:$CDECK_PORT" CDECK_URL="http://127.0.0.1:$CDECK_PORT"
export SHOT="$ROOT/.claude/skills/impeccable/scripts/impeccable shot" SHOTS="$PWD/.impeccable/shots"

# Chromium's own sandbox doesn't start inside an Agent's.
CHROME=$(ls -d "$HOME"/.cache/ms-playwright/chromium-*/chrome-linux64/chrome 2>/dev/null | tail -1)
CHROME=${CHROME:-$(command -v chromium || command -v google-chrome || true)}
if [ -n "$CHROME" ]; then
  printf '#!/bin/sh\nexec "%s" --no-sandbox "$@"\n' "$CHROME" > "$S/browser"
  chmod +x "$S/browser"
  export IMPECCABLE_BROWSER="$S/browser"
fi

SAMPLES=${PREVIEW_SAMPLES:-1}
if [ "$SAMPLES" != 0 ]; then
cat > "$S/config/cdeck/workflows/sample.yaml" <<'YAML'
version: 1
projects: [Sample]
steps:
  - { id: ok, type: gate, message: "The brief is ready. Build it?", answers: [go, no] }
YAML
cat > "$S/config/cdeck/workflows/twice.yaml" <<'YAML'
version: 1
projects: [Sample]
steps:
  - { id: first, type: gate, message: "Begin the work?", answers: [go, no] }
  - { id: said, type: notify, message: "The work has begun" }
  - { id: second, type: gate, message: "Is the work done?", answers: [done, no] }
YAML
cat > "$S/config/cdeck/workflows/polish.yaml" <<'YAML'
version: 2
projects: [Sample]
steps:
  - { id: go, type: gate, message: "Start polishing?", answers: [go, no] }
  - id: polish
    type: repeat
    max: 3
    until: { value: review.verdict, in: [clean] }
    steps:
      - id: review
        type: model
        prompt: Is the work clean?
        findings: findings
        output:
          type: object
          required: [verdict, findings]
          properties:
            verdict: { type: string, enum: [clean, fix] }
            findings: { type: array }
      - id: decide
        type: condition
        value: review.verdict
        cases:
          fix:
            - { id: say, type: notify, message: "Fixing after {{ review.verdict }}" }
        otherwise: []
      - id: fix
        type: agent
        changes_files: false
        prompt: "Fix what the review found."
        settles: { findings: review, from: answers }
        output:
          type: object
          properties:
            answers: { type: array }
      - id: pages
        type: model
        prompt: Use the pages that changed.
        findings: findings
        output:
          type: object
          required: [findings]
          properties:
            findings: { type: array }
  - { id: done, type: notify, message: "Polished in {{ polish.pass }} Passes" }
YAML
# A review that may still block, and the Gate where you overrule it (ADR-0075).
cat > "$S/config/cdeck/workflows/overruled.yaml" <<'YAML'
version: 2
projects: [Sample]
steps:
  - { id: go, type: gate, message: "Review it?", answers: [go, no] }
  - id: review
    type: model
    prompt: Is the work clean?
    findings: findings
    output:
      type: object
      required: [findings]
      properties:
        findings: { type: array }
  - id: overrule
    type: gate
    message: The review still blocks.
    answers:
      - { answer: wrong, findings: rejected }
      - { answer: defer, findings: deferred }
      - stop
YAML
# A Repeat that waits for two values and ends its last Pass at the check (ADR-0080).
cat > "$S/config/cdeck/workflows/looked.yaml" <<'YAML'
version: 2
projects: [Sample]
steps:
  - id: polish
    type: repeat
    max: 3
    last_pass: check_only
    until:
      - { value: review.verdict, in: [clean] }
      - { value: try_it.result, in: [works, not_tried] }
    steps:
      - id: review
        type: model
        prompt: Is the work clean?
        output:
          type: object
          required: [verdict]
          properties:
            verdict: { type: string, enum: [clean, fix] }
      - id: try_it
        type: agent
        changes_files: false
        prompt: Use what changed.
        output:
          type: object
          required: [result]
          properties:
            result: { type: string, enum: [works, broken, not_tried] }
      - { id: fix, type: agent, changes_files: false, prompt: "Fix what was found." }
  - { id: build, type: agent, prompt: "Build it.", output: { type: object, required: [outcome], properties: { outcome: { type: string, enum: [passed, failed] } } } }
  - id: ship
    type: merge
    reviewed: [review.verdict, { value: try_it.result, in: [works, not_tried] }]
    tested: build.outcome
YAML
# A file whose Verify command names a directory the Sample Project doesn't have, so it has a warning.
cat > "$S/config/cdeck/workflows/checked.yaml" <<'YAML'
version: 1
projects: [Sample]
steps:
  - id: build
    type: agent
    prompt: Build it.
    verify:
      commands:
        - { run: npm test, dir: frontend }
YAML
fi
git -C "$S/project" init -q

# A stand-in for GitHub, which answers what cdeck reads of the Issues in one file.
if [ "${PREVIEW_SAMPLES:-1}" != 0 ]; then
mkdir -p "$S/bin"
export CDECK_PREVIEW_ISSUES="$S/issues.json"
cat > "$S/issues.json" <<'JSON'
{"sample/garden": {
  "42": {"title": "The planting calendar skips February in a leap year", "author": "octocat",
    "body": "Open the calendar in a leap year.\n\nThe 29th is missing, and everything sown that day is listed under March.",
    "comments": [["hubot", "I see the same with the harvest list."], ["octocat", "Only when the garden is set to a southern bed."]]},
  "43": {"title": "Watering reminders arrive twice", "author": null, "body": "Since last week.", "comments": []}
}}
JSON
cat > "$S/bin/gh" <<GH
#!/bin/sh
# What merge_sample adds is answered apart, once it has been called.
if [ -f "$S/pulls.json" ]; then
  case "\$*" in "pr "*|"repo "*|*"pullRequests("*) exec "$PY" "$S/pulls.py" "$S/pulls.json" "\$@" ;; esac
fi
exec "$PY" "$S/gh.py" "\$@"
GH
chmod +x "$S/bin/gh"
cat > "$S/gh.py" <<'PYTHON'
import json, os, re, sys, time

fields = dict(argument.split("=", 1) for before, argument in zip(sys.argv, sys.argv[1:]) if before == "-f")

# What a merge of `github_merge`'s asks: its one open Pull request, whose check is still running.
pulls = os.environ["CDECK_PREVIEW_ISSUES"] + ".pulls"
if os.path.exists(pulls):
    if sys.argv[1:3] == ["repo", "view"]:
        allowed = {"mergeCommitAllowed": True, "squashMergeAllowed": True, "rebaseMergeAllowed": True}
        print("main" if "defaultBranchRef" in sys.argv else json.dumps(allowed))
        sys.exit()
    if sys.argv[1:3] == ["pr", "list"]:
        with open(pulls) as file:
            print(file.read())
        sys.exit()
    for kind, listed in (("check-runs", "check_runs"), ("status", "statuses"), ("check-suites", "check_suites")):
        if any(argument.endswith("/" + kind) for argument in sys.argv):
            found = [{"name": "build", "status": "in_progress", "conclusion": None}] if kind == "check-runs" else []
            print(json.dumps({"total_count": len(found), listed: found}))
            sys.exit()

if "graphql" not in sys.argv:
    print("[]")
    sys.exit()
repo = f"{fields['owner']}/{fields['name']}"
if os.path.exists(os.environ["CDECK_PREVIEW_ISSUES"] + ".down"):
    sys.exit("error connecting to api.github.com")
with open(os.environ["CDECK_PREVIEW_ISSUES"]) as file:
    repos = json.load(file)
issues = repos.get(repo, {})
query = fields["query"]
for number in re.findall(r"issue\(number: (\d+)\)", query):
    if issues.get(number, {}).pop("slow", None):
        with open(os.environ["CDECK_PREVIEW_ISSUES"], "w") as file:
            json.dump(repos, file)
        time.sleep(25)
    if why := issues.get(number, {}).get("fail"):
        sys.exit(why)


def node(number):
    issue = issues[str(number)]
    return {"number": int(number), "title": issue["title"], "body": issue["body"],
            "url": f"https://github.com/{repo}/issues/{number}",
            "author": issue["author"] and {"login": issue["author"]},
            "labels": {"totalCount": 0, "nodes": []}}


repository, errors = {"hasIssuesEnabled": True}, []
if comments := re.search(r"issue\(number: (\d+)\) \{\s*comments", query):
    said = issues[comments[1]]["comments"]
    repository["issue"] = {"comments": {"totalCount": len(said), "pageInfo": {"hasNextPage": False}, "nodes": [
        {"author": {"login": who}, "createdAt": f"2026-01-0{day}T10:00:00Z", "lastEditedAt": None,
         "body": text, "isMinimized": False} for day, (who, text) in enumerate(said, 1)]}}
elif one := re.search(r"\bissue: issue\(number: (\d+)\)", query):  # the one Issue of a Task
    if issues[one[1]].get("closed"):
        state = {"state": "CLOSED", "stateReason": "COMPLETED", "closedAt": "2026-01-09T10:00:00Z"}
    else:
        state = {"state": "OPEN"}
    repository["issue"] = node(one[1]) | state
elif "issues(states: OPEN" in query:
    repository["issues"] = {"pageInfo": {"hasNextPage": False},
                            "nodes": [node(n) for n, issue in issues.items() if not issue.get("closed")]}
else:
    for alias in re.findall(r"(b\d+): pullRequests", query):  # none of the branch is merged
        repository |= {alias: {"nodes": []}, "defaultBranchRef": {"name": "main"}}
    # Other lookups: Issues no longer open, or their links. A closed one is as if gone.
    for alias, number in re.findall(r"(i\d+): issue\(number: (\d+)\)", query):
        if "parent {" in query:
            repository[alias] = {"parent": None, "blockedBy": {"totalCount": 0, "nodes": []}}
        else:
            repository[alias] = None
            errors.append({"type": "NOT_FOUND", "path": ["repository", alias], "message": "Not found"})
print(json.dumps({"data": {"repository": repository}, "errors": errors}))
sys.exit(1 if errors else 0)
PYTHON
export PATH="$S/bin:$PATH"
fi

(cd "$S" && exec "$ROOT/backend/.venv/bin/cdeck") > "$S/log" 2>&1 &
P=$!
i=0
until curl -sf "$URL/api/projects" > /dev/null; do
  i=$((i + 1))
  if ! kill -0 "$P" 2>/dev/null; then echo "The throwaway cdeck ended as it started:" >&2; cat "$S/log" >&2; exit 1; fi
  if [ $i -ge 60 ]; then echo "The throwaway cdeck did not answer at $URL within 60 tries:" >&2; cat "$S/log" >&2; exit 1; fi
  sleep 0.5
done

cat > "$S/api.sh" <<'SH'
api() {
  curl -sS --fail-with-body -X "$1" "$URL/api/$2" -H 'Content-Type: application/json' ${3:+-d "$3"}
  echo
}
SH
. "$S/api.sh"
if [ "$SAMPLES" = 0 ]; then
  mkdir -p "$SHOTS"
  sh -c ". \"$S/api.sh\"; $1"
  exit
fi
# Makes a Task from JSON and prints its number.
task() { api POST projects/1/tasks "$1" | "$PY" -c 'import json, sys; print(json.load(sys.stdin)["id"])'; }

api POST projects "{\"name\":\"Sample\",\"working_dir\":\"$S/project\"}" > /dev/null
NOW=$(task '{"title":"Sample Task in Now","body":"Some **text**.","column":"now"}')
LONG=$(task '{"title":"Sample Task with a title long enough to wrap over several lines on a phone, and on the Board","body":"Some **text**.","column":"next"}')
BLOCKED=$(task "{\"title\":\"Blocked sample Task\",\"column\":\"next\",\"blocked_by\":[$NOW]}")
PARENT=$(task '{"title":"Parent sample Task","column":"next"}')
CHILD=$(task "{\"title\":\"Open Child Task\",\"column\":\"later\",\"parent_id\":$PARENT}")
task "{\"title\":\"Finished Child Task\",\"column\":\"done\",\"parent_id\":$PARENT}" > /dev/null
task '{"title":"Sample Task in Later","column":"later"}' > /dev/null
task '{"title":"Sample Task in Done","column":"done"}' > /dev/null
api POST "tasks/$LONG/labels" '{"name":"enhancement"}' > /dev/null

# Notes by Category, some Superseded (ADR-0084).
NOTED=$(task '{"title":"Task with Notes of several Categories","body":"Some **text**.","column":"next"}')
note() { api POST "tasks/$NOTED/notes" "$1" | "$PY" -c 'import json, sys; print(json.load(sys.stdin)["id"])'; }
OLD_BRIEF=$(note '{"text":"Build it in one go.\n\nThen ship it.","category":"brief"}')
note "{\"text\":\"# Brief\\n\\nBuild it in two slices.\",\"category\":\"brief\",\"supersedes\":[$OLD_BRIEF]}" > /dev/null
SPEC=$(note '{"text":"## Spec\n\nWhat is to be built.","category":"spec"}')
note '{"text":"Keep the old table: a migration is not worth it.","category":"decision"}' > /dev/null
note '{"text":"Please keep the phone layout in mind."}' > /dev/null
api PATCH "notes/$SPEC/mark" "{\"superseded_by_task_id\":$LONG}" > /dev/null
# Only cdeck gives `continuation`, so the sample writes it into its own database.
HANDOFF=$(note '{"text":"## Handoff\n\nThe first slice is built."}')
"$PY" - "$S/cdeck.db" "$HANDOFF" <<'PYTHON'
import sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute("update note set author = 'agent', category = 'continuation' where id = ?", (int(sys.argv[2]),))
db.commit()
PYTHON
export NOTED
RUN=$(task '{"title":"Sample Task with a Run","body":"Some **text**.","column":"next"}')
api POST "tasks/$RUN/runs" '{"workflow_id":"sample","approved":{"title":"Sample Task with a Run","body":"Some **text**."}}' > /dev/null
export LONG BLOCKED PARENT CHILD

# The Assessment, the Project's Areas and Tracks, and Runs that show them.
api PATCH projects/1 '{"kinds":[{"name":"technical","description":"Fixes and features"},{"name":"human","description":"Work for you"},{"name":"design","description":"Interface design and layout"}],"areas":[{"name":"ui","description":"The interface"},{"name":"auth","description":"Sign-in"}],"tracks":[{"name":"human","workflow":"human","kinds":["human"]},{"name":"gated","workflow":"sample","areas":["auth"]},{"name":"small","workflow":"sample","efforts":["trivial","small"]},{"name":"default","workflow":"human"}]}' > /dev/null
ASSESSED=$(task '{"title":"Assessed sample Task","column":"next"}')
api PUT "tasks/$ASSESSED/assessment" '{"kind":"technical","effort":"small","areas":["ui"],"reason":"A small interface change"}' > /dev/null
UNTRIAGED=$(task '{"title":"Untriaged sample Task","column":"next"}')
RUN2=$(task '{"title":"Task whose Escalate kept the Track","column":"next"}')
api PUT "tasks/$RUN2/assessment" '{"kind":"technical","effort":"small","areas":["ui"],"reason":"A small interface change"}' > /dev/null
api POST "tasks/$RUN2/runs" '{"workflow_id":"sample","approved":{"title":"Task whose Escalate kept the Track","body":""}}' > /dev/null
RUN3=$(task '{"title":"Task that waits for a Track change","column":"next"}')
api PUT "tasks/$RUN3/assessment" '{"kind":"technical","effort":"trivial","areas":[]}' > /dev/null
api POST "tasks/$RUN3/runs" '{"workflow_id":"sample","approved":{"title":"Task that waits for a Track change","body":""}}' > /dev/null
# The Escalate and the Gate for a Track change are made by a Run of an Agent, so the sample writes
# what they leave behind into its own database.
"$PY" - "$S/cdeck.db" <<'PYTHON'
import json, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
small = {"kind": "technical", "effort": "small", "areas": []}
db.execute(
    "update run set assessment_changes = ? where id = 2",
    (json.dumps([{"before": small, "after": {**small, "areas": ["ui"]}, "reason": "It touches the interface too",
                  "source": "escalation", "track": "small", "place": 2}]),),
)
change = {
    "from_track": "small", "to_track": "gated", "reason": "It touches sign-in as well.",
    "workflow_name": "Sample", "workflow_id": "sample", "from_place": 2, "to_place": 1,
    "assessment_before": {"kind": "technical", "effort": "trivial", "areas": []},
    "assessment_after": {"kind": "technical", "effort": "trivial", "areas": ["auth"]},
}
definition = {"id": "cdeck:track", "type": "gate", "message": "Move the Task from small to gated?",
              "answers": ["go", "no"], "track_change": change}
db.execute("update step set key = 'cdeck:track', definition = ? where run_id = 3", (json.dumps(definition),))
db.execute("update run set track_to = 'gated', track_to_reason = ? where id = 3", (change["reason"],))
db.commit()
PYTHON
export ASSESSED UNTRIAGED
cat >> "$S/api.sh" <<SH
queued_run() {
  api POST tasks/$BLOCKED/runs '{"workflow_id":"sample","approved":{"title":"Blocked sample Task","body":""}}' > /dev/null
}
idea_sample() { api POST ideas '{"text":"Sample Idea","project_id":1}' > /dev/null; }
SH
. "$S/api.sh"

# A Run of the Repeat file in its second Pass: the Steps of a Pass are made by a Run of an Agent, so
# the sample writes them into its own database.
RUN4=$(task '{"title":"Task whose Run is polishing","column":"next"}')
api POST "tasks/$RUN4/runs" '{"workflow_id":"polish","approved":{"title":"Task whose Run is polishing","body":""}}' > /dev/null
"$PY" - "$S/cdeck.db" <<'PYTHON'
import json, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute("update step set state = 'succeeded', output = ? where run_id = 4 and key = 'go'", (json.dumps({"answer": "go"}),))


def finding(number, title, **more):
    return {
        "number": number, "title": title, "grade": "blocking", "basis": "spec",
        "where": "internal/ledger/sum.go:41", "problem": "The total adds a refunded line twice.",
        "trigger": "", "path": "", "outcome": "", "older": False, "state": "open", "reason": "", "covered_by": "",
    } | more


found = [
    finding(1, "A refunded line counts twice in the total", state="fixed"),
    finding(2, "The export of a long ledger is cut off without a word, as soon as it passes one page of results",
            where="internal/ledger/export/very_long_directory_name/another_one/pagination.go:128",
            problem="Only the first page is written.\nEvery page should be."),
    finding(3, "A helper has a misleading name", grade="tidy_up", basis="none", problem="Call it sumOfLines."),
    finding(4, "Dates print in the server's time zone", grade="other", state="deferred", older=True,
            reason="It is older than this change and nothing dangerous comes of it."),
    finding(5, "A comment is wordy", grade="other", basis="none", state="rejected",
            reason="Only listed: a matter of taste."),
    finding(6, "Totals round differently in the export", grade="other", state="deferred", older=True,
            reason="The export's own Task covers it.", covered_by="T-1"),
    finding(8, "A comment still names the old function", grade="tidy_up", basis="none"),
    finding(9, "A test name says the opposite of what it checks", grade="tidy_up", basis="none"),
]
answers = [
    {"number": 8, "result": "fixed", "reason": ""},
    {"number": 9, "result": "disputed", "reason": "The name says what is refused, which is what it checks."},
]
rows = [
    ("polish", "repeat", "running", {"pass": 2, "met": False}, None),
    ("review", "model", "succeeded", {"verdict": "fix", "findings": found}, 1),
    ("decide", "condition", "succeeded", None, 1),
    ("say", "notify", "succeeded", None, 1),
    ("fix", "agent", "succeeded", {"answers": answers}, 1),
    ("pages", "model", "succeeded", {"findings": []}, 1),
    ("review", "model", "running", None, 2),
]
for position, (key, kind, state, output, number) in enumerate(rows, start=1):
    db.execute(
        "insert into step (run_id, key, position, type, state, output, took_otherwise, accepted, pass_number, finish_owed, checks_seen, started_at) "
        "values (4, ?, ?, ?, ?, ?, 0, 0, ?, 0, 0, datetime('now'))",
        (key, position, kind, state, json.dumps(output) if output is not None else None, number),
    )
db.execute(
    "update step set definition = ? where run_id = 4 and key = 'polish'",
    (json.dumps({"id": "polish", "type": "repeat", "max": 3, "until": {"value": "review.verdict", "in": ["clean"]}, "steps": []}),),
)
db.commit()
PYTHON

# A Run at the Gate where a review still blocks.
RUN5=$(task '{"title":"Task whose review still blocks","column":"next"}')
OVERRULE=$(api POST "tasks/$RUN5/runs" '{"workflow_id":"overruled","approved":{"title":"Task whose review still blocks","body":""}}' \
  | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["id"])')
export OVERRULE
"$PY" - "$S/cdeck.db" "$OVERRULE" <<'PYTHON'
import json, sqlite3, sys
db, run = sqlite3.connect(sys.argv[1]), int(sys.argv[2])
blocking = {
    "grade": "blocking", "basis": "wrong_behaviour", "older": False, "state": "open", "reason": "", "covered_by": "",
}
found = [
    blocking | {"number": 1, "title": "A refunded line counts twice in the total", "where": "internal/ledger/sum.go:41",
                "problem": "The total adds a refunded line twice.", "trigger": "A refund in the period",
                "path": "sum() adds the refund as a line of its own", "outcome": "The total is too high"},
    blocking | {"number": 2, "title": "The export of a long ledger is cut off without a word, as soon as it passes one page of results",
                "where": "internal/ledger/export/very_long_directory_name/another_one/pagination.go:128",
                "problem": "Only the first page is written.", "trigger": "", "path": "", "outcome": "", "basis": "spec"},
]
db.execute("update step set state = 'succeeded', output = ? where run_id = ? and key = 'go'", (json.dumps({"answer": "go"}), run))
for position, (key, kind, state, output, finished) in enumerate(
    [("review", "model", "succeeded", {"findings": found}, True), ("overrule", "gate", "waiting", None, False)], start=1
):
    db.execute(
        "insert into step (run_id, key, position, type, state, output, took_otherwise, accepted, finish_owed, checks_seen, started_at, finished_at) "
        "values (?, ?, ?, ?, ?, ?, 0, 0, 0, 0, datetime('now'), case when ? then datetime('now') end)",
        (run, key, position, kind, state, json.dumps(output) if output is not None else None, finished),
    )
db.execute("update run set state = 'at_gate' where id = ?", (run,))
db.commit()
PYTHON

# A Draft of the Project's lists, as an Agent in a Session submits it, and a waiting Task it moves.
MOVED=$(task '{"title":"Task a Draft would move","column":"next"}')
api PUT "tasks/$MOVED/assessment" '{"kind":"technical","effort":"small","areas":["auth"]}' > /dev/null
DRAFTER=$(task '{"title":"Set up Workflows for the docs","column":"now"}')
cat >> "$S/api.sh" <<'SH'
submit_draft() {
  curl -sS --fail-with-body -X POST "$URL/api/project-drafts" -H 'Content-Type: application/json' \
    -H 'X-Cdeck-Author: agent' -H "X-Cdeck-Session: $DRAFTER" -d '{"project_id":1,"reason":"'"$1"'","kinds":[{"name":"technical","description":"Fixes and features"},{"name":"human","description":"Work for you"},{"name":"design","description":"Interface design and layout"},{"name":"docs","description":"Writing and keeping the documents"}],"areas":[{"name":"ui","description":"Pages and components"},{"name":"auth","description":"Sign-in"},{"name":"api","description":"The HTTP API"}],"tracks":[{"name":"human","workflow":"human","kinds":["human"]},{"name":"small","workflow":"sample","efforts":["trivial","small"]},{"name":"gated","workflow":"sample","areas":["auth"]},{"name":"api-docs","workflow":"docs-flow","kinds":["docs"],"areas":["api"]},{"name":"default","workflow":"human"}]}' > /dev/null
}
SH
. "$S/api.sh"
export DRAFTER MOVED

# What needs you, by how long it has: the Runs of the sample file are put in the other states in the
# sample's own database, and a Session is a tmux pane marked as cdeck marks an Agent's.
cat >> "$S/api.sh" <<SH
desk_verdicts() { "$PY" "$S/verdicts.py" "$S/cdeck.db" "$S/ledger"; }
SH
cat > "$S/verdicts.py" <<'PYTHON'
import json, os, sqlite3, subprocess, sys, urllib.request
from datetime import UTC, datetime, timedelta

database, repository = sys.argv[1:]

def post(path, body):
    request = urllib.request.Request(
        f"{os.environ['URL']}/api/{path}", json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request) as answer:
        return json.load(answer)

def git(*args):
    who = ["-c", "user.name=Sample", "-c", "user.email=sample@example.test"]
    done = subprocess.run(["git", "-C", repository, *who, *args], check=True, capture_output=True, text=True)
    return done.stdout.strip()

os.makedirs(repository)
git("init", "-q", "-b", "main")
git("commit", "-q", "--allow-empty", "-m", "Begin")
head = git("rev-parse", "HEAD")
project = post("projects", {"name": "Ledger", "working_dir": repository})["id"]
with open(os.path.join(os.environ["XDG_CONFIG_HOME"], "cdeck/workflows/ledger.yaml"), "w") as file:
    file.write("version: 2\nprojects: [Ledger]\nsteps:\n  - { id: ok, type: gate, message: \"Go?\", answers: [go] }\n")
db = sqlite3.connect(database)
merge = {"id": "ship", "type": "merge"}
definition = {"version": 2, "steps": [{"id": "craft", "type": "agent"}, merge]}
now = datetime.now(UTC) - timedelta(minutes=25)
at = now.strftime("%Y-%m-%d %H:%M:%S.%f")
long = (
    "`prove.result` is `failed`: two tests of the export of a long ledger fail on "
    "internal/ledger/export/very_long_directory_name/another_one/pagination_test.go"
)
for number, (title, state, verdict) in enumerate(
    (
        ("Round amounts to the cent", "completed", {"ready": True}),
        ("Export a long ledger in pages", "completed", {"ready": False, "reason": long}),
        ("Import the old accounts", "completed", {"ready": False, "ended_by_answer": True}),
        ("Rename the columns", "failed", {"ready": False, "reason": "It conflicts with the default branch in ledger.go."}),
    )
):
    task = post(f"projects/{project}/tasks", {"title": title, "column": "next"})["id"]
    made = post(f"tasks/{task}/runs", {"workflow_id": "ledger", "approved": {"title": title, "body": ""}})["id"]
    git("branch", f"work-{number}")
    db.execute("update task set worktree_branch = ? where id = ?", (f"work-{number}", task))
    verdict = {"commit": head, "changed_files": True} | verdict
    db.execute(
        "update run set state = ?, workflow = ?, merge_verdict = ?, finished_at = ? where id = ?",
        (state, json.dumps(definition), json.dumps(verdict), at, made),
    )
    db.execute("delete from step where run_id = ?", (made,))
    failed = state == "failed"
    for position, (key, kind, was) in enumerate(
        (("craft", "agent", "succeeded"), ("ship", "merge", "failed" if failed else "skipped"))
    ):
        db.execute(
            "insert into step (run_id, key, position, type, state, started_at, finished_at) values (?, ?, ?, ?, ?, ?, ?)",
            (made, key, position, kind, was, at, at),
        )
    db.commit()
db.commit()
PYTHON
cat >> "$S/api.sh" <<SH
needs_you_ages() { "$PY" "$S/ages.py" "$S/cdeck.db"; }
SH
cat > "$S/ages.py" <<'PYTHON'
import json, os, sqlite3, subprocess, sys, time, urllib.request
from datetime import UTC, datetime, timedelta

def post(path, body):
    request = urllib.request.Request(
        f"{os.environ['URL']}/api/{path}", json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request) as answer:
        return json.load(answer)

def make(title, **fields):
    return post("projects/1/tasks", {"title": title, "column": "next"} | fields)["id"]

def run(title, **fields):
    task = make(title, **fields)
    return post(f"tasks/{task}/runs", {"workflow_id": "sample", "approved": {"title": title, "body": ""}})["id"]

def ago(**length):
    return (datetime.now(UTC) - timedelta(**length)).strftime("%Y-%m-%d %H:%M:%S.%f")

long = "Long name of a Parent Task that has to wrap between the parts of the line on a phone"
gate, second, ahead = run("At a Gate for minutes"), run("At a Gate for hours"), run("This device's clock is behind")
asking = run("Has questions, with a title long enough to wrap before the number of its Task", parent_id=make(long), column="later")
failed, cancelled, unknown = run("Failed weeks ago"), run("Cancelled a day ago"), run("Failed at a time not known")
child = run("Child Run on its own and nested")
db = sqlite3.connect(sys.argv[1])
for of, length in ((gate, {"minutes": 12}), (second, {"hours": 2, "minutes": 3}), (ahead, {"minutes": -5})):
    db.execute("update step set started_at = ? where run_id = ?", (ago(**length), of))
db.execute("update run set state = 'asking' where id = ?", (asking,))
db.execute("update step set type = 'agent' where run_id = ?", (asking,))
[step] = db.execute("select id from step where run_id = ?", (asking,)).fetchone()
db.execute(
    "insert into attempt (step_id, number, state, agent, directory, limits, started_at, finished_at, questions) "
    "values (?, 1, 'succeeded', 'claude-code', '', '{}', ?, ?, 'Which one?')",
    (step, ago(minutes=59), ago(minutes=48)),
)
ends = ((failed, "failed", ago(days=23, hours=4)), (cancelled, "cancelled", ago(days=1, hours=4)),
        (unknown, "failed", None), (child, "failed", ago(minutes=7)))
for of, state, ended in ends:
    by = "other" if state == "cancelled" else None
    db.execute("update run set state = ?, finished_at = ?, cancelled_by = ? where id = ?", (state, ended, by, of))
    db.execute("update step set state = 'failed' where run_id = ?", (of,))
db.execute("update run set parent_run_id = ? where id = ?", (failed, child))
db.commit()
for title, state, seconds in (("Session that needs input", "needs_input", 250), ("Session that is ready", "ready", 11100)):
    task = make(title)
    name, since = f"task-{task}", int(time.time()) - seconds
    subprocess.run(["tmux", "-f", "/dev/null", "new-session", "-d", "-s", name, "sleep 600"], check=True)
    subprocess.run(["tmux", "set-option", "-t", name, "@cdeck_task", str(task)], check=True)
    marks = {"@cdeck_claude": str(task), "@cdeck_started": str(since), "@cdeck_state": f"{state}:{since}", "@cdeck_key": name}
    for option, value in marks.items():
        subprocess.run(["tmux", "set-option", "-p", "-t", name, option, value], check=True)
PYTHON

# A live Session of a stand-in Agent, which takes a prompt as Claude Code does and reports it through
# the hook cdeck gives Claude Code.
cat >> "$S/api.sh" <<SH
live_session() {
  LIVE=\$(api POST projects/1/tasks '{"title":"Task with a live Session","body":"Some **text**.","column":"next"}' |
    "$PY" -c 'import json, sys; print(json.load(sys.stdin)["id"])')
  export LIVE
  tmux -f /dev/null new-session -d -x 120 -y 40 -s "task-\$LIVE" "exec '$PY' '$S/agent.py' '$ROOT' '$S' \$LIVE"
  tmux set-option -t "task-\$LIVE" @cdeck_task "\$LIVE"
  tmux set-option -p -t "task-\$LIVE" @cdeck_key "\$(printf %032d "\$LIVE")"
  tmux set-option -p -t "task-\$LIVE" @cdeck_started "\$(date +%s)"
  tmux set-option -p -t "task-\$LIVE" @cdeck_claude "\$LIVE"
  timeout 20 sh -c 'until [ -e "$S/agent-ready" ]; do sleep 0.1; done'
}
reply() { printf '%s' "\$1" > "$S/reply.tmp"; mv "$S/reply.tmp" "$S/reply"; }
context() {
  printf '%s' "\$1" > "$S/context.tmp"; mv "$S/context.tmp" "$S/context"
  timeout 20 sh -c 'while [ -e "$S/context" ]; do sleep 0.1; done'
}
SH
cat > "$S/agent.py" <<'PYTHON'
import json, os, pathlib, select, shutil, subprocess, sys, time, tty

root, home, task = sys.argv[1], pathlib.Path(sys.argv[2]), sys.argv[3]
hook = f"{root}/backend/src/cdeck/agents/claude_code/session_hook.py"
saving = [shutil.which("tmux"), str(home / "data/cdeck/exchanges"), task.zfill(32), task, str(time.time())]

conversation = 1

def report(name, **fields):
    event = json.dumps({"hook_event_name": name, "session_id": f"stand-in-{conversation}", **fields})
    subprocess.run([sys.executable, "-S", hook, *saving], input=event, text=True, check=True)

status_line = f"{root}/backend/src/cdeck/agents/claude_code/session_status_line.py"

def report_usage(percent):
    used = float(percent) if percent else None
    window = {"current_usage": {"input_tokens": 1} if percent else None, "used_percentage": used}
    reset = time.time() + 3600
    limits = {name: {"used_percentage": of, "resets_at": reset} for name, of in (("five_hour", 12), ("seven_day", 30))}
    data = json.dumps({"model": {"display_name": "Opus 5"}, "context_window": window, "rate_limits": limits})
    subprocess.run([sys.executable, "-S", status_line, shutil.which("tmux"), "", "", ""], input=data, text=True, check=True)

def marked():
    shown = ["tmux", "display-message", "-p", "-t", os.environ["TMUX_PANE"], "#{@cdeck_claude}"]
    return subprocess.run(shown, capture_output=True, text=True).stdout.strip()

tty.setraw(0)
print("\033[?2004hStand-in Agent\r\n> ", end="", flush=True)
while not marked():
    time.sleep(0.05)
report("SessionStart", source="startup")
(home / "agent-ready").touch()
typed = b""
while True:
    if select.select([0], [], [], 0.1)[0]:
        typed += os.read(0, 65536)
    # A pasted text may hold line ends of its own: only an Enter after it sends it.
    if typed.endswith(b"\r") and typed.count(b"\033[200~") == typed.count(b"\033[201~"):
        prompt = typed.replace(b"\033[200~", b"").replace(b"\033[201~", b"").replace(b"\x13", b"")
        prompt, typed = prompt.decode().rstrip("\r").replace("\r", "\n"), b""
        if prompt == "/clear":  # which Claude Code reports as a new conversation, not a prompt
            conversation += 1
            report("SessionStart", source="clear")
            print("\033[2J\033[H> ", end="", flush=True)
            continue
        report("UserPromptSubmit", prompt=prompt)
        print(prompt.replace("\n", "\r\n"), end="\r\n\r\nWorking...\r\n", flush=True)
    if (home / "context").exists():
        report_usage((home / "context").read_text())
        (home / "context").unlink()
    if (home / "reply").exists():
        reply = (home / "reply").read_text()
        (home / "reply").unlink()
        print(reply.replace("\n", "\r\n"), end="\r\n\r\n> ", flush=True)
        report("Stop", last_assistant_message=reply, background_tasks=[])
PYTHON

# A Run in each state of its page, made as the ones above are.
cat >> "$S/api.sh" <<SH
run_states() {
  "$PY" "$S/states.py" "$S/cdeck.db" "$S/attempts" > "$S/states" && . "$S/states"
}
SH
cat > "$S/states.py" <<'PYTHON'
import json, os, pathlib, sqlite3, subprocess, sys, urllib.request
from datetime import UTC, datetime, timedelta

def post(path, body):
    request = urllib.request.Request(
        f"{os.environ['URL']}/api/{path}", json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request) as answer:
        return json.load(answer)

def run(title, **fields):
    task = post("projects/1/tasks", {"title": title, "column": "next"} | fields)["id"]
    return post(f"tasks/{task}/runs", {"workflow_id": "sample", "approved": {"title": title, "body": ""}})["id"]

def ago(minutes):
    return (datetime.now(UTC) - timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S.%f")

QUESTIONS = """How should the merge be completed, given that the sandbox does not let me write `.claude/agents/implementer.md` and `.codex/agents/implementer.toml`?

Recommended: run it yourself in a normal terminal, after reviewing those two files with `git diff fe3eb419 origin/main -- .claude .codex`:
  cd /home/someone/.local/share/cdeck/worktrees/179-wizard-settings-not-accepted-after-installing-11169efb
  git fetch origin main
  git merge --no-ff origin/main
  git merge-base --is-ancestor origin/main HEAD
  git diff origin/main...HEAD --stat   (should list the same 11 files)
There are no conflicts with 5478e176. If the fetch brings newer commits, rerun the suites.

2. Should the old setting still be read?
Recommended: yes, for one version, with a warning in the log that names the new setting.

3. The build takes its list of languages from a file of its own. Which of these is meant to win?
  a) the file, as it is today
  b) the setting, with the file as what it falls back to
Recommended: b, as the setting is what the user chose last."""
REASON = (
    "It touches the installer and the contract between the wizard and the settings it writes, but the change "
    "itself is small: one name is out of date, and the tests that cover it are next to it. Nothing is deleted "
    "and no data moves, so it does not need a review of its own before it is built."
)
TITLE = 'Wizard: "Settings were not accepted: subtitles.languages" after installing the Plitvice build on a clean device'

db = sqlite3.connect(sys.argv[1])
db.execute("pragma busy_timeout = 10000")
directories = pathlib.Path(sys.argv[2])

def change(table, of, **fields):
    names = ", ".join(f"{name} = ?" for name in fields)
    values = [json.dumps(v) if isinstance(v, dict | list) else v for v in fields.values()]
    db.execute(f"update {table} set {names} where id = ?", (*values, of))

def step_of(run_id):
    return db.execute("select id from step where run_id = ? order by position desc", (run_id,)).fetchone()[0]

def attempt(step, state="succeeded", limits=None, **fields):
    directory = directories / str(step)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "status.json").write_text(json.dumps({"steering": True, "extending": True}))
    row = {"step_id": step, "number": 1, "state": state, "agent": "claude-code", "directory": str(directory),
           "limits": json.dumps(limits or {"minutes": 30, "usd": 5, "turns": 80}), "started_at": ago(24),
           "finished_at": None if state == "running" else ago(3)} | fields
    db.execute(f"insert into attempt ({', '.join(row)}) values ({', '.join('?' * len(row))})", tuple(row.values()))

def before(run_id, count=9):
    """Steps that Succeeded before the last one, for a timeline that scrolls."""
    db.execute("update step set position = ? where run_id = ?", (count, run_id))
    for position in range(count):
        db.execute(
            "insert into step (run_id, key, position, type, state, took_otherwise, accepted, finish_owed, checks_seen, started_at, finished_at) "
            "values (?, ?, ?, 'agent', 'succeeded', 0, 0, 0, 0, ?, ?)",
            (run_id, f"part-{position + 1}", position, ago(90), ago(80)),
        )
        attempt(db.execute("select last_insert_rowid()").fetchone()[0], cost_usd=0.4, turns=12)

GATES = {}

def write_workflow(run_id):
    """The Run's copy of its Workflow, of the Steps it was given here, which cdeck looks each up in."""
    steps = []
    for key, kind in db.execute("select key, type from step where run_id = ? order by position", (run_id,)):
        more = {"gate": GATES.get(run_id, {"message": "Build it?", "answers": ["go", "no"]}),
                "agent": {"prompt": "Build it."}, "merge": {"resolve": {}},
                "delegate": {"workflow": "sample", "tasks": "create", "approved_by": "ok", "at_a_time": 1},
                "join": {"delegate": "delegate"}}
        steps.append({"id": key, "type": kind} | more.get(kind, {}))
    workflow = json.loads(db.execute("select workflow from run where id = ?", (run_id,)).fetchone()[0])
    change("run", run_id, workflow=workflow | {"steps": steps})

# Every Run first, through the API, so that no write here holds the database while cdeck writes.
asking, short, combine = run(TITLE), run("Short question"), run("Combine the Child Tasks of the settings page")
gate = run("Task whose Gate has many Answers")
failed = run("Task whose Run failed at its limit")
accept, cancelled = run("Task whose Run changed a branch"), run("Task whose Run you cancelled")
parent = run("Parent Task whose Child Runs were cancelled with it")
children = [run(f"Child Task {n} with a title long enough to wrap on a phone") for n in range(1, 13)]
running, completed = run("Task whose Run is being steered"), run("Task whose Run completed")
queued = run("Task whose Run is Queued, with a title long enough to wrap on its Card")
joining = run("Task whose Run waits At a Join")
joined = run("Child Task the At a Join Run waits for")
moved, retested = run("Task whose branch moved after its tests"), run("Task whose Merge step was retried")
resolving = {name: run(f"Task whose Merge step {what}") for name, what in (
    ("running", "is resolving a Conflict"), ("merged", "merged a Resolution"),
    ("untested", "has an untested Resolution"), ("failed", "could not resolve a Conflict"))}

for of, kind, questions in ((asking, "agent", QUESTIONS), (short, "agent", "Which one?"), (combine, "combine", QUESTIONS)):
    change("run", of, state="asking")
    step = step_of(of)
    change("step", step, type=kind, key="build")
    attempt(step, questions=questions, cost_usd=0.8, turns=20)
change("run", asking, track="small", track_place=2, assessment_source="triage", assessment_reason=REASON,
       assessment={"kind": "technical", "effort": "small", "areas": ["ui", "auth"]},
       workflow_name="Small change with a Workflow name that is long")
before(asking)
change("step", step_of(short), pass_number=2)

answers = ["build it as it stands", "build it, but leave the installer out of this change", "write the brief again",
           "split it into Child Tasks", "stop"]
GATES[gate] = {"answers": answers,
               "message": "The brief is ready.\n\n" + "It covers the installer, the settings it writes and the tests. " * 14}
before(gate)

for of in (failed, accept, cancelled, completed, parent):
    change("run", of, finished_at=ago(3))
change("run", failed, state="failed")
change("step", step_of(failed), type="agent", key="build", state="failed", failure_reason="time_limit",
       failure_message="The step reached its time limit of 30 minutes, and was stopped. " * 6)
attempt(step_of(failed), state="failed", reason="time_limit", cost_usd=2.1, turns=61)
before(failed)
change("run", accept, state="failed")
change("step", step_of(accept), type="agent", key="build", state="failed", failure_reason="refs_changed",
       failure_message="Branches or tags changed while the step ran.",
       ref_changes=[{"ref": f"refs/heads/topic-{n}", "old": None, "new": "5478e176"} for n in range(6)])
attempt(step_of(accept), state="failed", reason="refs_changed")
change("run", cancelled, state="cancelled", cancelled_by="user")
change("step", step_of(cancelled), type="agent", key="build", state="cancelled")
attempt(step_of(cancelled), state="cancelled")
change("run", parent, state="cancelled", cancelled_by="user")
change("step", step_of(parent), type="join", key="join", state="cancelled")
for child in children:
    change("run", child, state="cancelled", cancelled_by="parent_cancelled", parent_run_id=parent, finished_at=ago(3))
    change("step", step_of(child), type="agent", key="build", state="cancelled")
change("run", completed, state="completed")
change("step", step_of(completed), state="succeeded", output={"answer": "go"}, finished_at=ago(3))
before(completed)
change("run", running, state="running")
change("step", step_of(running), type="agent", key="build", state="running")
# In place of its supervisor: a process named by its directory, which ends when the preview deletes it.
kept = str(directories / str(step_of(running)))
WAIT = "import pathlib, sys, time\nwhile pathlib.Path(sys.argv[1]).exists(): time.sleep(1)"
directories.joinpath(str(step_of(running))).mkdir(parents=True)
supervisor = subprocess.Popen([sys.executable, "-c", WAIT, kept], stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
attempt(step_of(running), state="running", supervisor_pid=supervisor.pid)
before(running)

def difference(path, text="@@ -1,2 +1,2 @@\n same\n-theirs\n+both of them", what="changed"):
    return {"path": path, "change": what, "binary": False, "text": text, "lines_left_out": 0}

FILES = ["src/settings/a_module_with_a_long_name_to_wrap_on_a_phone.py", "docs/settings.md"]

def merging(made, branch="T-12/settings-page"):
    merged = [{"index": 0, "task_id": 1, "run_id": None, "issue_number": None,
               "title": "Sample Task merged by hand, so with no Run", "commit": "0" * 40}]
    conflict = {"commit": "c" * 40, "into": "d" * 40, "paths": FILES, "tree": "e" * 40, "markers": {}}
    stored = {"branch": branch, "child_branch": "main", "entry": {}, "conflict": conflict, "onto": [], "merged": merged}
    if made:
        files = [{"path": path, "reason": "Both sides added a setting here, so both are kept, in the order of the file.",
                  "against_onto": difference(path), "against_merged": difference(path)} for path in FILES]
        shown = {"onto": {"branch": branch, "children": []}, "merged": {"branch": "main", "children": merged},
                 "files": files, "other_files": [difference("src/settings/__init__.py")]}
        stored["resolution"] = {"merge_commit": made, "shown": shown}
    return stored

VERIFIED = {"passed": True, "commands": [{"run": "make test", "dir": ".", "exit_code": 0, "timed_out": False, "output": ""}], "uncommitted": []}
FAILED_VERIFY = {"passed": False, "commands": [{"run": "make test", "dir": ".", "exit_code": 1, "timed_out": False,
                 "output": "1 failed: the settings page lists a setting twice"}], "uncommitted": []}

def resolved(made, tested):
    return {"files": FILES, "other_files": ["src/settings/__init__.py"], "merge_commit": made, "tested": tested}

for name, of in resolving.items():
    state = {"running": "running", "merged": "completed", "untested": "completed", "failed": "failed"}[name]
    change("run", of, state=state, finished_at=None if state == "running" else ago(3))
    step = step_of(of)
    change("step", step, type="merge", key="merge")
    made = "abcdef1234567890" + "0" * 24
    if name == "running":
        change("step", step, state="running", output={"fixes": [], "resolved": [resolved(made, None)]})
        attempt(step, merging=json.dumps(merging(made)), verification=json.dumps(FAILED_VERIFY), cost_usd=0.6, turns=14)
        kept = str(directories / str(step))
        supervisor = subprocess.Popen([sys.executable, "-c", WAIT, kept], stdin=subprocess.DEVNULL,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        attempt(step, state="running", number=2, supervisor_pid=supervisor.pid,
                verify_round=json.dumps({"number": 1, "rounds": 2}))
    elif name == "merged":
        change("step", step, state="succeeded", finished_at=ago(3), output={
            "pull_request": "https://github.com/someone/sample/pull/12", "head": made, "merge_commit": "f" * 40,
            "method": "merge", "fixes": [], "resolved": [resolved(made, "verify")]})
        attempt(step, merging=json.dumps(merging(made)), verification=json.dumps(VERIFIED), cost_usd=0.6, turns=14)
    elif name == "untested":
        change("step", step, state="skipped", finished_at=ago(3), output={"fixes": [], "resolved": [resolved(made, None)]},
               skip_reason="Nothing tested the commit that holds an Agent's Resolution: no Verify command ran on it and no "
               "GitHub check passed on it, so nothing was merged. The Resolution stays on the branch and the Task waits "
               "To review: look at it, then Merge it yourself.")
        attempt(step, merging=json.dumps(merging(made)), cost_usd=0.6, turns=14)
    else:
        change("step", step, state="failed", finished_at=ago(3), output={"fixes": [], "resolved": []},
               failure_reason="merge_conflict", failure_message="Merging main into T-12/settings-page conflicts in "
               + ", ".join(FILES) + ". The Agent could not resolve it: the two sides contradict each other on the default value.")
        attempt(step, state="failed", reason="merge_conflict", merging=json.dumps(merging(None)), cost_usd=0.6, turns=14)

change("run", queued, state="queued")
change("step", step_of(queued), type="agent", key="fix", state="waiting", waiting_for="cap")
# The Child Run stays at its Gate, so the Join holds: cdeck ends one with no Child Run left to wait for.
change("run", joined, parent_run_id=joining, parent_step_key="delegate")
change("run", joining, state="at_join")
change("step", step_of(joining), type="delegate", key="delegate", state="succeeded",
       output={"runs": [{"index": 0, "run_id": joined}]}, started_at=ago(4), finished_at=ago(3))
db.execute("insert into step (run_id, key, position, type, state, took_otherwise, accepted, finish_owed, checks_seen, started_at) "
           "values (?, 'join', 1, 'join', 'running', 0, 0, 0, 0, ?)", (joining, ago(3)))

for of in (asking, short, combine, gate, failed, accept, cancelled, parent, *children, running, completed, queued, joining, *resolving.values()):
    write_workflow(of)

def tested_then_merge(run_id, *records):
    """A Run of `prove` and `merge` with these records, as (key, state, replaced), on a Task whose
    branch has moved since `prove` ran.
    """
    workflow = json.loads(db.execute("select workflow from run where id = ?", (run_id,)).fetchone()[0])
    change("run", run_id, workflow=workflow | {"steps": [
        {"id": "prove", "type": "agent", "prompt": "Prove it.", "changes_files": False, "output": {
            "type": "object", "properties": {"result": {"type": "string", "enum": ["passed", "failed"]}}}},
        {"id": "merge", "type": "merge", "tested": "prove.result"}]})
    db.execute("update task set worktree_branch = 'moved-work' where id = (select task_id from run where id = ?)", (run_id,))
    db.execute("delete from attempt where step_id in (select id from step where run_id = ?)", (run_id,))
    db.execute("delete from step where run_id = ?", (run_id,))
    for position, (key, state, replaced) in enumerate(records):
        db.execute(
            "insert into step (run_id, key, position, type, state, replaced, took_otherwise, accepted, finish_owed, "
            "checks_seen, started_at, finished_at) values (?, ?, ?, ?, ?, ?, 0, 0, 0, 0, ?, ?)",
            (run_id, key, position, "agent" if key == "prove" else "merge", state, replaced, ago(20), ago(10)),
        )
        step = db.execute("select last_insert_rowid()").fetchone()[0]
        if key == "prove":
            change("step", step, output={"result": "passed"})
            attempt(step, head_before="1" * 40, head_after="1" * 40, cost_usd=0.4, turns=12)
        elif state == "failed":
            change("step", step, failure_reason="merge_not_tested", failure_message=
                   "The commit that would be merged was not tested, so nothing was merged.")

project = str(pathlib.Path(sys.argv[1]).parent / "project")
for command in (["commit", "-q", "--allow-empty", "-m", "Work"], ["branch", "-f", "moved-work"]):
    subprocess.run(["git", "-C", project, "-c", "user.name=Sample", "-c", "user.email=sample@example.com", *command],
                   check=True)
change("run", moved, state="failed", finished_at=ago(3))
tested_then_merge(moved, ("prove", "succeeded", 0), ("merge", "failed", 0))
change("run", retested, state="completed", finished_at=ago(3))
tested_then_merge(retested, ("prove", "succeeded", 1), ("merge", "failed", 1),
                  ("prove", "succeeded", 0), ("merge", "succeeded", 0))
change("step", step_of(gate), definition=GATES[gate] | {"id": "ok", "type": "gate"})
db.commit()
for name, of in (("ASKING", asking), ("ASKING_SHORT", short), ("ASKING_COMBINE", combine), ("GATE_MANY", gate),
                 ("FAILED", failed), ("FAILED_ACCEPT", accept), ("PARENT_CANCELLED", parent), ("CANCELLED", cancelled),
                 ("RUNNING", running), ("COMPLETED", completed), ("QUEUED", queued), ("AT_JOIN", joining),
                 ("MERGE_MOVED", moved), ("MERGE_RETESTED", retested),
                 ("CANCELLED_CHILD", children[0]), *((f"MERGE_{name.upper()}", of) for name, of in resolving.items())):
    print(f"export {name}={of}")
PYTHON

# A Project of its own, made only when asked for, whose Run is not ready to merge: its Run page
# and the Merge dialog show why.
cat >> "$S/api.sh" <<SH
not_ready_run() {
  "$PY" "$S/not_ready.py" "$S" > "$S/not_ready" && . "$S/not_ready"
}
SH
cat > "$S/not_ready.py" <<'PYTHON'
import json, os, pathlib, sqlite3, subprocess, sys, urllib.error, urllib.request

root = pathlib.Path(sys.argv[1])
repo, worktree, branch = root / "ledger", root / "ledger-worktree", "T-1/round-totals"

def call(method, path, body):
    request = urllib.request.Request(
        f"{os.environ['URL']}/api/{path}", json.dumps(body).encode(), {"Content-Type": "application/json"}, method=method
    )
    try:
        with urllib.request.urlopen(request) as answer:
            return json.load(answer)
    except urllib.error.HTTPError as error:
        sys.exit(f"{method} {path}: {error.read().decode()}")

def git(directory, *args):
    command = ["git", "-C", str(directory), "-c", "user.name=Sample", "-c", "user.email=sample@example.com", *args]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()

def commit(name, message):
    (worktree / name).write_text(message)
    git(worktree, "add", name)
    git(worktree, "commit", "-qm", message)
    return git(worktree, "rev-parse", "HEAD")

repo.mkdir()
git(repo, "init", "-qb", "main")
git(repo, "commit", "-qm", "Start", "--allow-empty")
git(repo, "worktree", "add", "-qb", branch, str(worktree))
reviewed = commit("sum.go", "Round totals once")
head = commit("names.go", "Rename the helper that sums lines")

(root / "config/cdeck/workflows/ledger.yaml").write_text(
    "version: 2\nprojects: [Ledger]\nsteps:\n  - { id: ok, type: gate, message: Proceed, answers: [go] }\n"
)
project = call("POST", "projects", {"name": "Ledger", "working_dir": str(repo)})["id"]
call("PATCH", f"projects/{project}", {"parallel_sessions": True})
title = "Totals of a long ledger are rounded twice"
task = call("POST", f"projects/{project}/tasks", {"title": title, "column": "next"})["id"]
run = call("POST", f"tasks/{task}/runs", {"workflow_id": "ledger", "approved": {"title": title, "body": ""}})["id"]

def finding(number, title, **more):
    return {"number": number, "title": title, "grade": "blocking", "basis": "spec", "where": "sum.go:41",
            "problem": "The total is off by one cent.", "trigger": "", "path": "", "outcome": "", "older": False,
            "state": "open", "reason": "", "covered_by": ""} | more

found = [finding(1, "A refunded line counts twice in the total"),
         finding(2, "The export is cut off without a word as soon as it passes one page of results"),
         finding(3, "A helper has a misleading name", grade="tidy_up", basis="none", state="fixed")]
workflow = {"version": 2, "steps": [
    {"id": "review", "type": "model", "findings": "findings"},
    {"id": "suite", "type": "agent"},
    {"id": "ship", "type": "merge", "reviewed": "review.verdict", "tested": "suite.outcome"}]}
verdict = {
    "ready": False, "code": "merge_not_reviewed", "commit": head, "changed_files": True,
    "reason": "`review.verdict` is `fix`, with 2 blocking findings still open.",
    "reviews": [{"step": "review", "field": "verdict", "value": "fix", "holds": False, "why": "not_said"}],
    "test": {"step": "suite", "field": "outcome", "value": "passed", "holds": True, "commit": head},
    "verify": "passed", "default_moved_on": False,
    "commits_since_review": [{"commit": head, "subject": "Rename the helper that sums lines"}],
    "findings": {"open": 2, "fixed": 1, "rejected": 0, "deferred": 0, "overruled": 0},
}
db = sqlite3.connect(root / "cdeck.db")
db.execute("pragma busy_timeout = 10000")
db.execute("update task set worktree_branch = ?, worktree_path = ? where id = ?", (branch, str(worktree), task))
db.execute("update run set state = 'completed', finished_at = datetime('now'), workflow = ?, merge_verdict = ? where id = ?",
           (json.dumps(workflow), json.dumps(verdict), run))
db.execute("delete from step where run_id = ?", (run,))
db.execute(
    "insert into step (run_id, key, position, type, state, output, took_otherwise, accepted, finish_owed, checks_seen, started_at, finished_at) "
    "values (?, 'review', 1, 'model', 'succeeded', ?, 0, 0, 0, 0, datetime('now'), datetime('now'))",
    (run, json.dumps({"verdict": "fix", "findings": found})),
)
db.execute(
    "insert into step (run_id, key, position, type, state, output, took_otherwise, accepted, finish_owed, checks_seen, started_at, finished_at) "
    "values (?, 'suite', 2, 'agent', 'succeeded', ?, 0, 0, 0, 0, datetime('now'), datetime('now'))",
    (run, json.dumps({"outcome": "passed"})),
)
db.commit()
print(f"export NOT_READY={run} NOT_READY_TASK={task}")
PYTHON

# The Ledger on GitHub, for a Merge that waits for checks (ADR-0086).
cat >> "$S/api.sh" <<SH
github_merge() {
  not_ready_run && "$PY" "$S/github_merge.py" "$S" > "$S/github_merge" && . "$S/github_merge"
}
SH
cat > "$S/github_merge.py" <<'PYTHON'
import json, os, pathlib, subprocess, sys, urllib.request

root = pathlib.Path(sys.argv[1])
origin, repo = root / "ledger-origin.git", root / "ledger"
subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", str(origin)], check=True)
subprocess.run(["git", "-C", str(repo), "push", "-q", "origin", "main"], check=True)
head = subprocess.run(["git", "-C", str(repo), "rev-parse", "T-1/round-totals"], check=True, capture_output=True, text=True).stdout.strip()
(root / "issues.json.pulls").write_text(json.dumps([
    {"url": "https://github.com/sample/ledger/pull/7", "isDraft": False, "baseRefName": "main", "headRefOid": head}
]))
with urllib.request.urlopen(f"{os.environ['URL']}/api/projects") as answer:
    project = next(p["id"] for p in json.load(answer) if p["name"] == "Ledger")
request = urllib.request.Request(
    f"{os.environ['URL']}/api/projects/{project}", json.dumps({"github_repo": "sample/ledger"}).encode(),
    {"Content-Type": "application/json"}, method="PATCH",
)
urllib.request.urlopen(request).close()
print(f"export MERGE_HEAD={head}")
PYTHON

# The Ledger's Run again, as of a copy of a Workflow made before `reviewed` and `tested`.
cat >> "$S/api.sh" <<SH
unnamed_run() {
  not_ready_run && "$PY" "$S/unnamed.py" "$S" \$NOT_READY
}
SH
cat > "$S/unnamed.py" <<'PYTHON'
import json, pathlib, sqlite3, sys

db = sqlite3.connect(pathlib.Path(sys.argv[1]) / "cdeck.db")
db.execute("pragma busy_timeout = 10000")
run = sys.argv[2]
workflow, verdict = (json.loads(v) for v in db.execute("select workflow, merge_verdict from run where id = ?", (run,)).fetchone())
merge = next(s for s in workflow["steps"] if s["type"] == "merge")
del merge["reviewed"], merge["tested"]
verdict |= {"ready": True, "code": None, "reason": None, "reviews": None, "test": None, "commits_since_review": None}
db.execute("update run set workflow = ?, merge_verdict = ? where id = ?", (json.dumps(workflow), json.dumps(verdict), run))
db.commit()
PYTHON

# Intake (ADR-0082), in a Project of its own. What arrives there is made as it was before, and then
# put there in the sample's own database.
cat >> "$S/api.sh" <<SH
intake_samples() {
  "$PY" "$S/intake.py" "$S" > "$S/intake" && . "$S/intake"
}
issue_body() { "$PY" "$S/issue.py" "$S/issues.json" "\$1" body "\$2"; }
issue_close() { "$PY" "$S/issue.py" "$S/issues.json" "\$1" closed yes; }
issue_slow() { "$PY" "$S/issue.py" "$S/issues.json" "\$1" slow yes; }
issue_fail() { "$PY" "$S/issue.py" "$S/issues.json" "\$1" fail "\$2"; }
github_down() { touch "$S/issues.json.down"; }
github_up() { rm -f "$S/issues.json.down"; }
SH
cat > "$S/issue.py" <<'PYTHON'
import json, sys

path, number, field, value = sys.argv[1:]
with open(path) as file:
    issues = json.load(file)
issues["sample/garden"][number][field] = value
with open(path, "w") as file:
    json.dump(issues, file)
PYTHON
cat > "$S/intake.py" <<'PYTHON'
import json, os, pathlib, sqlite3, subprocess, sys, time, urllib.error, urllib.request

root = pathlib.Path(sys.argv[1])
directory = root / "garden"


def call(method, path, body=None, agent=False):
    headers = {"Content-Type": "application/json"} | ({"X-Cdeck-Author": "agent"} if agent else {})
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(f"{os.environ['URL']}/api/{path}", data, headers, method=method)
    try:
        with urllib.request.urlopen(request) as answer:
            return json.load(answer)
    except urllib.error.HTTPError as error:
        sys.exit(f"{method} {path}: {error.read().decode()}")


directory.mkdir()
subprocess.run(["git", "-C", str(directory), "init", "-q"], check=True)
for name, projects in (("triage", "Garden"), ("weed", "Garden")):
    (root / f"config/cdeck/workflows/{name}.yaml").write_text(
        f"version: 2\nprojects: [{projects}]\nsteps:\n  - {{ id: ok, type: gate, message: Ready, answers: [go, no] }}\n"
    )
project = call("POST", "projects", {"name": "Garden", "working_dir": str(directory), "github_repo": "sample/garden"})["id"]
call("PATCH", f"projects/{project}", {"triage_workflow": "triage"})
call("POST", f"projects/{project}/sync")


def tasks():
    return call("GET", f"projects/{project}/tasks")


for _ in range(100):
    linked = {t["issue_number"]: t["id"] for t in tasks() if t["issue_number"]}
    if len(linked) == 2:
        break
    time.sleep(0.1)


def make(title, agent=False, **fields):
    return call("POST", f"projects/{project}/tasks", {"title": title} | fields, agent=agent)["id"]


origin = make("Show the planting calendar by month", column="next")
run = call("POST", f"tasks/{origin}/runs", {"workflow_id": "weed", "approved": {"title": "Show the planting calendar by month", "body": ""}})["id"]
finding = make("The calendar's export prints dates in the server's time zone",
               body="Deferred from the calendar's review: finding #1.\n\n**Problem:** dates print in the server's zone.")
by_agent = make("Add a frost warning to the calendar", agent=True,
                body="An Agent wrote this Task.\n\n## What to build\n\n" + "A warning on the days frost is forecast. " * 30)
spec = make("Seed library: keep track of what is in the drawer", agent=True, body="The spec, with its Child Tasks.")
part = make("List the packets", agent=True, parent_id=spec)
make("Warn when a packet runs low", agent=True, parent_id=spec)
wordy = make("Watering schedule: when the forecast says rain tomorrow, skip the beds that are not under cover, "
             "and say so in the reminder rather than sending none at all", agent=True)
make("Sharpen the secateurs", column="later")
call("POST", f"tasks/{by_agent}/labels", {"name": "needs-triage"})
call("POST", f"tasks/{linked[42]}/labels", {"name": "bug"})

db = sqlite3.connect(root / "cdeck.db")
db.execute("pragma busy_timeout = 10000")
db.execute("insert into findingtask (run_id, step_key, number, task_id, covered) values (?, 'review', 1, ?, 0)", (run, finding))
for task in (linked[42], linked[43], finding, by_agent, spec, part, part + 1, wordy):
    db.execute("update task set \"column\" = 'intake', taken_on_at = null where id = ?", (task,))
for position, task in enumerate((linked[42], linked[43], finding, by_agent, spec, wordy)):
    db.execute("update task set position = ? where id = ?", (position, task))
db.commit()
print(f"export GARDEN={project} ISSUE={linked[42]} GHOST={linked[43]} FINDING={finding} BY_AGENT={by_agent} "
      f"SPEC={spec} PART={part} WORDY={wordy}")
PYTHON

# A Task whose branch can be merged, on a GitHub that the stand-in `gh` makes of a bare repository.
cat >> "$S/api.sh" <<SH
merge_sample() {
  "$PY" "$S/merge.py" "$S" > "$S/merge" && . "$S/merge"
}
SH
cat > "$S/merge.py" <<'PYTHON'
import json, os, pathlib, sqlite3, subprocess, sys, urllib.request

root = pathlib.Path(sys.argv[1])
repo, origin, worktree = root / "orchard", root / "orchard.git", root / "orchard-worktree"
branch = "T-1/prune-in-winter"

def post(path, body):
    request = urllib.request.Request(
        f"{os.environ['URL']}/api/{path}", json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request) as answer:
        return json.load(answer)

def git(directory, *args):
    command = ["git", "-C", str(directory), "-c", "user.name=Sample", "-c", "user.email=sample@example.com", *args]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()

repo.mkdir()
git(repo, "init", "-qb", "main")
git(repo, "commit", "-qm", "Start", "--allow-empty")
subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
git(repo, "remote", "add", "origin", str(origin))
git(repo, "push", "-q", "origin", "main")
git(repo, "worktree", "add", "-qb", branch, str(worktree))
(worktree / "pruning.md").write_text("Prune in winter.\n")
git(worktree, "add", "pruning.md")
git(worktree, "commit", "-qm", "Prune in winter")

project = post("projects", {"name": "Orchard", "working_dir": str(repo), "github_repo": "sample/orchard"})["id"]
task = post(f"projects/{project}/tasks", {"title": "Write down when to prune", "column": "next"})["id"]
(root / "pulls.json").write_text(json.dumps({"repo": "sample/orchard", "origin": str(origin), "pulls": []}))
db = sqlite3.connect(root / "cdeck.db")
db.execute("pragma busy_timeout = 10000")
db.execute("update task set worktree_branch = ?, worktree_path = ? where id = ?", (branch, str(worktree), task))
db.commit()
print(f"export MERGE={task} MERGE_ORIGIN={origin} MERGE_HEAD={git(worktree, 'rev-parse', 'HEAD')}")
PYTHON
cat > "$S/pulls.py" <<'PYTHON'
import json, re, subprocess, sys
from datetime import UTC, datetime

path, *arguments = sys.argv[1:]
with open(path) as file:
    state = json.load(file)
pulls = state["pulls"]


def git(*args):
    command = ["git", "-C", state["origin"], *args]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()


def now():
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def save():
    with open(path, "w") as file:
        json.dump(state, file)


def option(name):
    return arguments[arguments.index(name) + 1]


match arguments[:2]:
    case ["repo", "view"]:
        if "--jq" in arguments:
            print("main")
        else:
            print(json.dumps({"mergeCommitAllowed": True, "squashMergeAllowed": True, "rebaseMergeAllowed": True}))
    case ["pr", "list"]:
        print(json.dumps([
            {"url": p["url"], "isDraft": False, "baseRefName": "main",
             "headRefOid": git("rev-parse", f"refs/heads/{p['head']}")}
            for p in pulls if p["head"] == option("--head") and "merged" not in p
        ]))
    case ["pr", "create"]:
        url = f"https://github.com/{state['repo']}/pull/{len(pulls) + 1}"
        pulls.append({"url": url, "head": option("--head"), "created": now()})
        save()
        print(url)
    case ["pr", "merge"]:
        [pull] = [p for p in pulls if p["url"] == arguments[2]]
        head = git("rev-parse", f"refs/heads/{pull['head']}")
        if head != option("--match-head-commit"):
            sys.exit("Head branch was modified.")
        git("update-ref", "refs/heads/main", head)
        pull["merged"] = {"at": now(), "commit": head}
        save()
    case ["api", "graphql"]:
        [query] = [a.removeprefix("query=") for a in arguments if a.startswith("query=")]
        repository = {"hasIssuesEnabled": True, "defaultBranchRef": {"name": "main"}}
        for alias, branch in re.findall(r'(b\d+): pullRequests\(headRefName: ("[^"]*")', query):
            repository[alias] = {"nodes": [
                {"url": p["url"], "createdAt": p["created"], "mergedAt": p["merged"]["at"],
                 "headRefOid": p["merged"]["commit"], "baseRefName": "main",
                 "mergeCommit": {"oid": p["merged"]["commit"]},
                 "headRepository": {"nameWithOwner": state["repo"]}}
                for p in pulls if p["head"] == json.loads(branch) and "merged" in p
            ]}
        print(json.dumps({"data": {"repository": repository}}))
    case _:
        sys.exit(f"The stand-in gh does not know: {' '.join(arguments[:2])}")
PYTHON

submit_draft 'The API has documents of its own, which need a Workflow that checks them.'

cat >> "$S/api.sh" <<SH
parent_runs() {
  "$PY" "$S/parents.py" "$S/cdeck.db" > "$S/parents" && . "$S/parents"
}
SH
cat > "$S/parents.py" <<'PYTHON'
import json, os, sqlite3, sys, urllib.request

def post(path, body):
    request = urllib.request.Request(
        f"{os.environ['URL']}/api/{path}", json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request) as answer:
        return json.load(answer)

def make(title, **fields):
    return post("projects/1/tasks", {"title": title} | fields)["id"]

def run(task, title):
    return post(f"tasks/{task}/runs", {"workflow_id": "sample", "approved": {"title": title, "body": ""}})["id"]

def parent(title, states):
    of = make(title, column="next")
    runs = []
    for number, state in enumerate(states, 1):
        name = f"{title}, part {number}"
        child = make(name, column="later", parent_id=of)
        if state:
            runs.append((run(child, name), state))
    return of, runs

db = sqlite3.connect(sys.argv[1], timeout=10)
joined, children = parent("Parent whose Run is joining", ["completed"] * 3 + ["at_gate", "queued", None])
worked, done = parent("Parent whose Child Runs finished", ["completed", "completed", None])
joining = run(joined, "Parent whose Run is joining")
for child, state in children + done:
    db.execute("update run set state = ? where id = ?", (state, child))
    if state == "completed":
        db.execute("update step set state = 'succeeded' where run_id = ?", (child,))
for child, _ in children:
    db.execute("update run set parent_run_id = ?, parent_step_key = 'delegate' where id = ?", (joining, child))
db.execute("update run set state = 'at_join' where id = ?", (joining,))
output = {"runs": [{"index": i, "run_id": child} for i, (child, _) in enumerate(children)]}
db.execute("update step set type = 'delegate', key = 'delegate', state = 'succeeded', output = ? where run_id = ?",
           (json.dumps(output), joining))
db.execute("insert into step (run_id, key, position, type, state, took_otherwise, accepted, finish_owed, checks_seen, started_at) "
           "values (?, 'join', 1, 'join', 'running', 0, 0, 0, 0, datetime('now'))", (joining,))
db.commit()
print(f"export JOINED_PARENT={joined} WORKED_PARENT={worked}")
PYTHON

# The Gate cdeck adds for a suggestion of Triage's (ADR-0089), which only a Run of an Agent opens,
# so the sample writes what it leaves behind into its own database.
cat >> "$S/api.sh" <<SH
suggestions() {
  "$PY" "$S/suggestions.py" "$S/cdeck.db" > "$S/suggestions" && . "$S/suggestions"
}
SH
cat > "$S/suggestions.py" <<'PYTHON'
import json, os, sqlite3, sys, urllib.request

def post(path, body):
    request = urllib.request.Request(
        f"{os.environ['URL']}/api/{path}", json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request) as answer:
        return json.load(answer)

def task(title, column="next", **fields):
    return post("projects/1/tasks", {"title": title, "column": column} | fields)

def run(title, **fields):
    made = task(title, **fields)
    return post(f"tasks/{made['id']}/runs", {"workflow_id": "sample", "approved": {"title": title, "body": ""}})["id"], made

header = task("Show the Plan limits in the header")
long = task("Plan limits can't be seen on a phone, where the header has no room for them and the menu that "
            "could hold them is already full of rows", column="later")
done = task("Read the Plan limits from Claude Code", column="done")
REASON = ("Both ask for the same figures in the same place. The other one already names "
          "frontend/src/usage/UsageReadout.tsx, which is where either would be built.")
waiting = {
    "SUGGEST_ONE": (run("Add the usage figures to the header"), "duplicate", [header]),
    "SUGGEST_MANY": (run("A Task that says what several others say already, with a title long enough to wrap "
                         "over several lines of a Card and of the Desk on a phone"), "duplicate", [header, long, done]),
    "SUGGEST_DONE": (run("Remember the last Project you looked at"), "already_done", []),
    "SUGGEST_NOT_WORTH": (run("A tooltip flickers once in a very narrow window"), "not_worth_doing", []),
    "SUGGEST_BLOCKED": (run("Warn before a Plan limit is reached"), "blocked", [header]),
}
parent = run("Rework the usage figures")
task("Move the figures into a menu", column="later", parent_id=parent[1]["id"])
waiting["SUGGEST_PARENT"] = (parent, "duplicate", [header])
waiting["CLOSED"] = (run("Put the Plan limits at the top of each page"), "duplicate", [header, done])

db = sqlite3.connect(sys.argv[1], timeout=10)
for (run_id, _), value, related in waiting.values():
    record = {
        "value": value, "reason": REASON, "local": False, "assessment_reason": "A small interface change",
        "assessment": {"kind": "technical", "effort": "small", "areas": ["ui"]},
        "related": [{"task_id": t["id"], "number": t["number"], "title": t["title"]} for t in related],
    }
    definition = {"id": "cdeck:suggestion", "type": "gate", "message": "Triage suggests something.",
                  "answers": ["accept", "refuse"], "suggestion": record}
    db.execute("update step set key = 'cdeck:suggestion', definition = ? where run_id = ?",
               (json.dumps(definition), run_id))
db.commit()
db.close()

closed = waiting.pop("CLOSED")[0]
post(f"runs/{closed[0]}/answer", {"answer": "accept"})
for name, ((run_id, _), _, _) in waiting.items():
    print(f"export {name}={run_id}")
print(f"export CLOSED_TASK={closed[1]['number']}")
PYTHON

# The Priorities a Task can have, by where each comes from, and a Queue of several of them.
cat >> "$S/api.sh" <<SH
priorities() {
  run_states && parent_runs && "$PY" "$S/priorities.py" "$S/cdeck.db" "\$QUEUED" "\$JOINED_PARENT" > "$S/priorities" && . "$S/priorities"
}
SH
cat > "$S/priorities.py" <<'PYTHON'
import json, os, sqlite3, sys, urllib.request

database, queued, joined = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])

def call(method, path, body=None):
    request = urllib.request.Request(
        f"{os.environ['URL']}/api/{path}", None if body is None else json.dumps(body).encode(),
        {"Content-Type": "application/json"}, method=method,
    )
    with urllib.request.urlopen(request) as answer:
        return json.load(answer)

tracks = [{"name": "human", "workflow": "human", "kinds": ["human"]},
          {"name": "gated", "workflow": "sample", "areas": ["auth"]},
          {"name": "small", "workflow": "sample", "efforts": ["trivial", "small"], "priority": "high"},
          {"name": "default", "workflow": "human"}]
call("PATCH", "projects/1", {"tracks": tracks})
title = "Task that waits as Normal"
normal = call("POST", "projects/1/tasks", {"title": title, "column": "next"})["id"]
run = call("POST", f"tasks/{normal}/runs", {"workflow_id": "sample", "approved": {"title": title, "body": ""}})["id"]

db = sqlite3.connect(database, timeout=10)
urgent = db.execute("select task_id from run where id = ?", (queued,)).fetchone()[0]
call("PUT", f"tasks/{urgent}/priority", {"priority": "urgent"})
call("PUT", f"tasks/{joined}/priority", {"priority": "low"})
child = db.execute(
    "select run.task_id from run join task on task.id = run.task_id where task.parent_id = ? and run.state = 'queued'",
    (joined,),
).fetchone()[0]
# As `run_states` leaves its Queued Run: it waits for a free place, which the Running one holds.
workflow = json.loads(db.execute("select workflow from run where id = ?", (run,)).fetchone()[0])
db.execute("update run set state = 'queued', workflow = ? where id = ?",
           (json.dumps(workflow | {"steps": [{"id": "fix", "type": "agent", "prompt": "Build it."}]}), run))
db.execute("update step set type = 'agent', key = 'fix', state = 'waiting', waiting_for = 'cap' where run_id = ?", (run,))
db.commit()

def number(task):
    return call("GET", f"tasks/{task}")["number"]

print(f"export URGENT={number(urgent)} NORMAL={number(normal)} PARENT_LOW={number(joined)} CHILD_LOW={number(child)}")
PYTHON

mkdir -p "$SHOTS"
sh -c ". \"$S/api.sh\"; $1"
