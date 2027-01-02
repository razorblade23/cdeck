# Triage assesses a Task, and a Project's Tracks route it

Status: accepted, all built. Supersedes ADR-0043. Amends ADR-0026 and ADR-0036. Amended by [ADR-0064](0064-each-project-has-its-own-kinds.md): Kinds are each Project's own list, in Edit project, not one global list in Settings. Amended by T-1123: the Desk no longer leaves `trivial` Runs out of In progress (see the addendum). Amended by [ADR-0082](0082-tasks-you-did-not-make-wait-in-intake-until-you-take-them-on.md): after a Take on, the Approval carries over only to a Track that allows it. Amended by [ADR-0088](0088-a-run-merges-without-you-only-where-its-tasks-track-allows-it-too.md): a Track also says whether its Runs may merge without you. Amended by [ADR-0089](0089-triage-reads-the-code-and-may-suggest-closing-a-task.md): a Gate can come before the Assessment is saved, and Triage leaves a Note (see the addendum).

A Track used to be both what the model said about a Task and the path it took, from one global list. That cannot express "anything touching `finance` needs you, a typo in `docs` can run alone", which differs per Project and cuts across size. So the model now only describes, and each Project decides.

## The Assessment

Triage sets a Task's **Assessment**: one **Kind** (a global list in Settings, with the built-in `technical` and `human`), one **Effort** (`trivial < small < large`, fixed) and any number of **Areas** (each Project's own list, with descriptions). A Task without one is untriaged. It is a field of its own, not Labels, because an Agent can change Labels and could then drop `finance` to slip past a gated Workflow. Only Triage, an Escalate and you set it; Agents read it through `{{ task }}`.

Triage is told the values by `{{ kinds }}` and `{{ areas }}`, and cdeck fills in the `enum` of each as an Attempt starts. Every Kind and Area is offered, used by a rule or not: a true description costs nothing, and the catch-all handles it. A hand-written `enum` still works.

An Agent step declares `assess: { when, kind, effort, areas, reason }` in place of `track:`. Triage gives `kind` and `effort`; an Escalate gives only the parts it revises and keeps the rest, and the `areas` it gives replace the list.

## Tracks route

A **Track** is now a Project's rule: a condition on Kind (one of a set), Effort (one of a set) and Areas (include one of a set), any part left out, and the Workflow it runs. A Project's Tracks are an ordered list and the first match wins, so the order is the policy. The list always begins with `Kind is human → human` and ends in a catch-all whose Workflow you pick, `human` for a new Project; neither can be removed. A Task's Track is never stored: cdeck matches the current rules whenever it needs one (the Card, `▷ Run`, a Run ending), so editing the rules moves every waiting Task, but never an Unfinished Run, which keeps the Workflow it began with. You change a Task's Assessment on the Card while it has no Unfinished Run, never its Track; Dispatching a Workflow by hand covers exceptions.

Trust stays in Workflow files, as ADR-0026 had it: an Area makes a Task "need you" only by a rule that sends it to a Workflow with Gates, or to `human`. Nothing switches Gates on from outside a file.

## Approval

Triage setting the first Assessment passes its Approval on once, as before, and a Step on a local Backend still waits for your Dispatch. An Escalate that leaves the Track as it was is recorded and the Run carries on. One that changes it ends the Run, and the move passes a Gate unless the new Track is `human`: Tracks have no order, and an Assessment revised downwards can be the one that escapes review, so the size-order rule of ADR-0026 and ADR-0043 goes. ADR-0036's "choosing `human` sets `ready-for-human`" applies to a move to the `human` Track.

## Considered Options

- **The model picks among combined Tracks** (`ui-trivial`, `auth-small`): the list multiplies, and the model alone decides whether `finance` work runs without you.
- **The Areas as Labels**: already there, but an Agent can remove one.
- **The most cautious matching Track wins**: cdeck would have to rank Workflows by trust, which it cannot.
- **Several Workflows on one Task at once**: Runs would fight over one branch; a Workflow that does both, or delegates, does the same.
- **Review by several people**: cdeck has one user and a Gate asks only you. Left for later.

## Consequences

- Moving over: each Task's `trivial`, `small` or `large` becomes that Effort with Kind `technical`, `human` becomes Kind `human` with Effort `small`. Each Project's picks become its rules: the fixed `human` rule, one rule per added Track (now a Kind of the same name and description, those in the size order too), the three Effort rules, the catch-all. Every Task routes as it did.
- Anything that keyed on the `trivial` Track keys on Effort `trivial`, such as the Desk leaving those Runs out of In progress.
- Kinds are edited in Settings, Areas and Tracks on Edit project, by you alone. A Kind or Area cannot be removed while any Task's Assessment (in Done and archived Projects too) or any rule has it; Workflow files naming a removed value become invalid.
- The Card shows the Assessment with its Track. Every Run shows its Track, the rule that matched and the reason; the Carry-over Note's "why the Track changed" holds the Assessment before and after.

## Addendum: Kinds are each Project's own

Above, Kinds are a global list in Settings, held by any Project that uses one. [ADR-0064](0064-each-project-has-its-own-kinds.md) changed that: each Project has its own Kinds, edited on Edit project beside its Areas and Tracks, and only that Project's Tasks and Tracks keep one from being removed.

## Addendum: the Desk lists `trivial` Runs (T-1123)

Above, the Desk leaves Runs of Tasks whose Effort is `trivial` out of In progress. T-1123 dropped that, because a Run under way was missing from the Desk while the Workflows page showed it. The Desk now lists them like any other Run.

## Addendum: a Gate before the Assessment, and a Note

Above, Triage's Run saves the first Assessment and goes to its Track at once. [ADR-0089](0089-triage-reads-the-code-and-may-suggest-closing-a-task.md) changed that: where Triage suggests closing the Task, or that another blocks it, the Run first waits at a Gate that cdeck adds, and the Assessment is saved only if the Task goes on. An Agent or Model step's `assess:` may also name a field that cdeck leaves on the Task as a Note.
