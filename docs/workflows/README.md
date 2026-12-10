# Example Workflows

Workflow files are YAML (`.yaml` or `.yml`) in `~/.config/cdeck/workflows/` (ADR-0014); cdeck never reads them from a
repository. Copy one there, set `projects:` to the name of your Project, and it appears under
`▷ Workflow` on a Task of that Project. The format is in [`spec.md`](spec.md). In the browser,
**New Workflow** can [start from](using.md#creating-renaming-duplicating-and-deleting) `triage.yaml`.

These files are reshaped once [Tracks](tracks.md) are built, with one Workflow per Track.

## triage.yaml

The reference pipeline: `/triage`, then `/implement`. Dispatch it on a Linked Task. It needs
Parallel Sessions on for the Project, because `/implement` changes files in the Task's Worktree;
where they are off the file is listed as unusable and can't be Dispatched.

1. A read-only `/triage` Agent step returns `outcome`, `category` and `comment` as structured
   output. It changes nothing on GitHub: it proposes. On `needs_info` the Run is
   [Asking](using.md#asking): you are asked the questions in `comment` in cdeck, each with a
   recommended answer. Your Answer runs the step again, and the rest of the Workflow acts on what
   it returns then.
2. A Condition on `outcome`:
   - `needs_info`, reached only if you carry on without answering: a Condition on `category` adds
     `bug` or `enhancement`; an Issue step posts the questions, removes `needs-triage` and adds
     `needs-info`; a Notify step tells you; the Run is Completed.
   - `ready_for_human`, `wontfix`, `blocked`: a Notification only.
   - `ready_for_agent`: the Run stops At a Gate and asks whether to post the brief and implement
     it. Answer `no` and nothing is written to GitHub: the Run is Completed. Answer `go` and a
     Condition on `category` adds `bug` or `enhancement`, an Issue step posts the brief (the
     triage `comment`), removes `needs-triage` and adds `ready-for-agent`, and then the
     `/implement` Agent step runs in the Task's Worktree with the brief in its prompt through
     `{{ triage.comment }}`. A Notify step reports how it ended. `/implement` may return
     `needs_info` too, with its questions and recommended answers in `summary`, and the Run is
     then Asking. Carry on without answering there and the Notify step only reports it: nothing
     more is written to GitHub.
3. A reply to questions posted on the Issue is a new Issue Comment. Dispatch the Workflow again
   for a new Run; a Run that has Completed leaves the Task free for it.

The prompts of both Agent steps ask for a recommended answer with every question, which is what
**Go with recommended** relies on. Keep that if you change them.

The labels `bug`, `enhancement`, `needs-triage`, `needs-info` and `ready-for-agent` must exist in
the repository. An Issue step that names a missing label fails before it writes anything; what earlier
steps wrote stays.

The `node` and `tests` grants and the `usd` and `minutes` limits are the ones the prototype used.
The `node` read path names one machine's Node version: change it to yours. Some read paths are
[refused](spec.md#grants-and-values), such as those exposing credentials. Review what `/implement`
changed like a stranger's pull request.

## breakdown.yaml

[`breakdown.yaml`](breakdown.yaml) is the [Breakdown](breakdown.md): `triage.yaml` plus a
`needs_spec` outcome for an Issue too big for one `/implement` step. Copy it together with
[`implement.yaml`](implement.yaml), which each Child Run carries out. It needs Parallel Sessions
for the same reason, and its labels, Grants and limits are those of `triage.yaml`. The Project
must be a repository and Linked to GitHub. Every outcome but `needs_spec` behaves as there, so a
small Issue still goes straight to `/implement` behind its Gate. A `needs_spec` Issue takes the
long path:

1. A read-only `spec` Agent step writes the goal, acceptance criteria, files and test plan. It
   declares `ask` for `needs_info`, so it may ask you questions, each with a recommended answer.
2. The spec Gate asks whether to post the spec and plan the work. `no` writes nothing and the Run
   is Completed.
3. On `go`, an Issue step posts the spec as a Comment on the Issue. The spec stays a Comment: it
   lives only there and in the Run's `spec` output.
4. A read-only `decompose` Agent step returns `subtasks`: a list of items, each with a `title`, a
   `body` and an optional `blocked_by`, the index of one earlier item. Its prompt requires each
   body to stand alone, with acceptance criteria and the context a Child Run needs, as that run
   sees only its own Issue. Read the list in the Run's drawer.
5. The plan Gate asks whether to approve the plan, and shows the Workflow and the Issues as they
   will be written. `no` completes the Run. Your `go` is the Approval of every Child Run, and then:
   - An Issue step creates the items as Sub-issues of the Issue, labelled `ready-for-agent` (at
     most 8), with a blocked-by link for each `blocked_by`.
   - A Delegate step begins one Child Run of `implement` on each Sub-issue. They run one at a
     time, and one that builds on another starts from that one's branch, so they form a stack.
     The `implement` Agent step must commit, or its Child Run Fails.
   - A Join step holds the Run At a Join until every child is Completed or Cancelled.
   - A read-only `review` Agent step checks the stack against the `spec` output and the children's
     summaries, and returns a `verdict` (`matches` or `gaps`) and `findings`.
   - A Notify step tells you how the children ended and what the review said. Nothing opens Pull
     requests: you review the branches and open them yourself.

The Gate messages use no template filters, so they can't count the list.
