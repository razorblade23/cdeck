# A Track picks the Workflow, and one Approval carries over a Track change

Status: accepted.

Amended by ADR-0036: a Track and a Triage label can disagree, and choosing the `human` Track sets `ready-for-human` but not the reverse. Amended by ADR-0039: a Follow-on Run on a Task that is held by a blocker waits in the Queue. Amended by ADR-0061: Triage sets an Assessment, a Project's ordered Tracks route it, and every Track change from inside a Run passes a Gate except to `human`. Amended by [ADR-0082](0082-tasks-you-did-not-make-wait-in-intake-until-you-take-them-on.md): after a Take on, the Approval carries over only to a Track that allows it.

Issues need very different amounts of process, and steering every Run by hand no longer fits how cdeck is used. A Task has a **Track**: `trivial`, `small` or `large`, in that order, or `human`, which stands apart. A Task without one is untriaged. Each Project picks, in a setting stored in cdeck, one Workflow for **Triage** and one for each of `trivial`, `small` and `large`. `human` has none. Gates stay Steps inside those Workflows: the Project setting only says which Workflow a Track runs, so raising trust means picking or editing a Workflow, never switching a Gate off from outside its file.

## Setting a Track

An Agent step may declare `track: { when, value, reason }`, shaped like `ask` (ADR-0021). When its output matches `when`, the Task's Track becomes the Track named in `value`, a required `enum` of Track names, with `reason` as the reason shown, and the Run ends there as Completed, with later Steps Skipped. Triage setting the first Track and an Agent step **Escalating** a Task are the same declaration. You may set, change or clear a Track on the Card while the Task has no Unfinished Run. Your change begins nothing and needs no Gate, as it is your own act.

A Child Run never changes Track: a Workflow that declares `track:` is refused as a Delegate step's target, so a Breakdown child cannot begin a Breakdown of its own (ADR-0024).

## Approval

This adds a fourth Approval to ADR-0013's Dispatch, label and ADR-0024's Gate Answer. When a Run sets the Track of an untriaged Task, or moves it down, cdeck begins one Run of the Workflow the Project picks for the new Track, approved by the ending Run's own Approval. When a Run moves a Task up, cdeck holds it At a Gate that cdeck adds itself and no file can leave out. The Gate shows the old Track, the new one, the reason and the Workflow that would run. Your `go` changes the Track, ends the Run as Completed and is the Approval of the next Run. Your `no` leaves the Track as it was and ends the Run as Completed. A move to `human` begins no Run and sends a Notification. A move to the same Track does nothing more.

An Approval carries over once. A Run that was itself begun by a carried-over Approval needs a Gate for any Track change that would begin another Run, so one Dispatch cannot bounce a Task between Tracks for ever.

The Agent chooses only among the Workflows you picked for the Project. It never chooses a Workflow's Steps, Gates or Grants. A Gate-free `trivial` Workflow therefore writes code from an Issue nobody read, behind the sandbox, its Grants and the draft Pull request only you open (ADR-0013, ADR-0020). That exposure is accepted: it is what a Gate-free Workflow is for.

## Considered Options

- **A Gate before every follow-on Run**, as ADR-0024 did for Child Runs: nothing to amend in ADR-0013, but a `trivial` Task would still wait for a click, which is what Tracks are meant to remove.
- **Triage branching inline**, as `breakdown.yaml` did: no new concept, but every change of policy is an edit to one large file, and an escalating step cannot leave its Workflow.
- **The mapping in Workflow files**, with a `track:` key and clash rules like Triggers (ADR-0018): stays beside the Grants at user level (ADR-0014), but the policy is meant to be set once per Project, in cdeck, and read in one place.
- **Per-Track switches on Gates**: a Gate in a file would then mean nothing on its own, and ADR-0023's rule that a Gate lies on every path to a creating step could be switched off.
- **Continuing the same Run on the bigger Workflow**: breaks "a Run keeps the copy it began with".
- **Mirroring the Track to GitHub as a label**: Issue steps write only literal labels (ADR-0013), so it would need a branch per Track in every Workflow, or a GitHub write outside Issue steps (ADR-0010). Left for later.

## Consequences

- The Track Workflows are security-relevant settings in cdeck's database, not in files. As with Workflow files under ADR-0022, anything that reaches cdeck's API, which has no login, can repoint a Track at a Gate-free Workflow (ADR-0013's last consequence). cdeck does not defend against that.
- A Track change ends the Run at its step, so a Workflow cannot write labels or comments after it. Writing before the declaring step, or in the next Run, is how.
- `▷ Run` on a Card begins the Workflow for the Task's Track, or Triage if untriaged. Dispatching any other Workflow by hand stays possible. Triggers are unchanged: a Trigger on the Triage Workflow begins triage, and its Approval carries over.
- An empty pick, or a picked Workflow that is invalid or does not name the Project, blocks that Track. Its Cards say why, and nothing falls back to another Workflow.
- `human` only notifies: no Run, and the Card stays in its Column (ADR-0012).
- Every Run shows its Track and why: triage's reason, the escalation reason or your override.
