# Example Workflows

Workflow files are YAML in `~/.config/cdeck/workflows/` (ADR-0014); cdeck never reads them from a
repository. Copy one there, set `projects:` to the name of your Project, and it appears under
`▷ Workflow` on a Task of that Project. The format is in `docs/workflow-spec.md`.

## triage.yaml

The first half of the reference pipeline. Dispatch it on a Linked Task.

1. A read-only `/triage` Agent step returns `outcome`, `category` and `comment` as structured
   output. It changes nothing on GitHub: it proposes.
2. A Condition on `outcome`:
   - `needs_info`: a Condition on `category` adds `bug` or `enhancement`; an Issue step posts the
     questions, removes `needs-triage` and adds `needs-info`; a Notify step tells you; the Run is
     Completed.
   - `ready_for_human`, `wontfix`, `blocked`: a Notification only.
   - `ready_for_agent`: a Notification only, for now. The Gate and `/implement` are not in this
     file yet.
3. A reply to the questions is a new Issue Comment. Dispatch the Workflow again for a new Run; a
   Run that has Completed leaves the Task free for it.

The labels `bug`, `enhancement`, `needs-triage` and `needs-info` must exist in the repository, or
the Issue step fails before writing anything.
