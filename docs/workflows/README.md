# Example Workflows

Workflow files are YAML (`.yaml` or `.yml`) in `~/.config/cdeck/workflows/` (ADR-0014); cdeck never reads them from a
repository. Copy one there, set `projects:` to the name of your Project, and it appears under
`▷ Workflow` on a Task of that Project. The format is in [`spec.md`](spec.md). In the browser,
**New Workflow** can [start from](using.md#creating-renaming-duplicating-and-deleting) `triage.yaml`.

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
