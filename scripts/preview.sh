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
#            its second Pass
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
#   api METHOD PATH [JSON]   calls the API: api POST tasks/$LONG/labels '{"name":"bug"}'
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
export CDECK_SYNC_TIMER_ENABLED=false CDECK_HANDOFF_SUMMARY=false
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

cat > "$S/config/cdeck/workflows/sample.yaml" <<'YAML'
version: 1
projects: [Sample]
steps:
  - { id: ok, type: gate, message: "The brief is ready. Build it?", answers: [go, no] }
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
        output:
          type: object
          required: [verdict]
          properties:
            verdict: { type: string, enum: [clean, fix] }
      - id: decide
        type: condition
        value: review.verdict
        cases:
          fix:
            - { id: say, type: notify, message: "Fixing after {{ review.verdict }}" }
        otherwise: []
      - { id: fix, type: agent, changes_files: false, prompt: "Fix what the review found." }
  - { id: done, type: notify, message: "Polished in {{ polish.pass }} Passes" }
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
git -C "$S/project" init -q

(cd "$S" && exec "$ROOT/backend/.venv/bin/cdeck") > "$S/log" 2>&1 &
P=$!
i=0
until curl -sf "$URL/api/projects" > /dev/null; do
  i=$((i + 1))
  if [ $i -ge 60 ] || ! kill -0 "$P" 2>/dev/null; then cat "$S/log" >&2; exit 1; fi
  sleep 0.5
done

cat > "$S/api.sh" <<'SH'
api() {
  curl -sS --fail-with-body -X "$1" "$URL/api/$2" -H 'Content-Type: application/json' ${3:+-d "$3"}
  echo
}
SH
. "$S/api.sh"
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

# A Run of the Repeat file in its second Pass: the Steps of a Pass are made by a Run of an Agent, so
# the sample writes them into its own database.
RUN4=$(task '{"title":"Task whose Run is polishing","column":"next"}')
api POST "tasks/$RUN4/runs" '{"workflow_id":"polish","approved":{"title":"Task whose Run is polishing","body":""}}' > /dev/null
"$PY" - "$S/cdeck.db" <<'PYTHON'
import json, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute("update step set state = 'succeeded', output = ? where run_id = 4 and key = 'go'", (json.dumps({"answer": "go"}),))
rows = [
    ("polish", "repeat", "running", {"pass": 2, "met": False}, None),
    ("review", "model", "succeeded", {"verdict": "fix"}, 1),
    ("decide", "condition", "succeeded", None, 1),
    ("say", "notify", "succeeded", None, 1),
    ("fix", "agent", "succeeded", {}, 1),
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
submit_draft 'The API has documents of its own, which need a Workflow that checks them.'

mkdir -p "$SHOTS"
sh -c ". \"$S/api.sh\"; $1"
