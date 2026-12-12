# Desk

The **Desk** is where cdeck opens, at `/`: one place, across all Projects, for what needs you. The [Board](board.md) is at `/board`; **Desk** and **Board** in the header switch between them. A path cdeck has no page for shows the Desk too.

The Desk has three sections, **Needs you**, **In progress** and **To review**. They are read together from `GET /api/desk`, and follow [changes](board.md#live-updates) without reloading.

## Needs you

Each item names its Project and Task, and opens when pressed:

- **A Run**: a Task whose latest Run is At a Gate (cdeck's own Gate for [moving up a Track](workflows/tracks.md) included), [Asking](workflows/using.md#asking), Failed, or Cancelled by something other than you. It shows the Run's state (an Asking Run reads **Has questions**), its Track and its current Step. It opens the Run's page, at `/runs/<id>`. A Failed or Cancelled Run stays until its Task has a newer Run, or the Task is deleted or its Project archived. A Run on the `trivial` Track is listed too when it needs you. A Run you Cancelled yourself is not, nor is a Child Run cancelled for its blocker's sake.
- **A Child Run** that needs you is listed on its own, labelled **Child of** its Parent's Task. Child Runs that don't need you are not listed.
- **A Session** that is [Needs input or Ready](sessions.md#waiting-on-you). It opens its [Terminal](terminal.md#terminal). Sessions in any other state are not listed.

With nothing waiting it says **Nothing needs you.**

## In progress

Each item is a Task whose latest Run is Queued, Running or At a Join. It names its Project and Task, and shows the Run's state, its Track and its current Step. A Queued Run also says what it waits for: a free place, its Session ending, its Worktree, the Plan limits, or the Child Run it builds on. Pressing it opens the Run's page.

- A Run on the `trivial` Track is never listed here. If it fails, asks or reaches a Gate, it is listed under Needs you.
- A Child Run is never listed on its own. Its Parent Run's item nests it, with its Task, state and current Step, and each opens that Child Run's page. A Child Run that needs you is also listed under Needs you.

With nothing in progress it says **Nothing in progress.**

## To review

Each item is a Task whose latest Run Completed after reaching an Agent step that changes files, while the Task is not in Done. It names its Project and Task, and shows the Track and the Step the Run ended at. It says **Pull request open** when the Task has a Pull request, as cdeck last knew it (it is not asked of GitHub on each read). Pressing it opens the Run's page.

The item leaves when the Task reaches Done or a newer Run begins. Opening a Pull request does not remove it. A Child Run is never listed here: its Parent Run's item nests it, as under In progress.

With nothing to review it says **Nothing to review.**

## Projects

Items of an archived Project are left out of every section. The **Project** list above the sections filters all three to one Project. It shows all Projects until you choose one, and again after a reload.

The **Desk** button in the header carries the number of Needs you items, across all Projects whatever the filter, and none at zero. The **Sessions** button lists every live Session and carries no count.
