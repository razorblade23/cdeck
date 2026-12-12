# Desk

The **Desk** is where cdeck opens, at `/`: one place, across all Projects, for what needs you. The [Board](board.md) is at `/board`; **Desk** and **Board** in the header switch between them. A path cdeck has no page for shows the Desk too.

So far the Desk has one section, **Needs you**. It is read from `GET /api/desk`, and follows [changes](board.md#live-updates) without reloading.

## Needs you

Each item names its Project and Task, and opens when pressed:

- **A Run**: a Task whose latest Run is At a Gate (cdeck's own Gate for [moving up a Track](workflows/tracks.md) included), [Asking](workflows/using.md#asking), Failed, or Cancelled by something other than you. It shows the Run's state (an Asking Run reads **Has questions**), its Track and its current Step. It opens the Run's page, at `/runs/<id>`. A Failed or Cancelled Run stays until its Task has a newer Run, or the Task is deleted or its Project archived. A Run on the `trivial` Track is listed too when it needs you. A Run you Cancelled yourself is not, nor is a Child Run cancelled for its blocker's sake.
- **A Child Run** that needs you is listed on its own, labelled **Child of** its Parent's Task. Child Runs that don't need you are not listed.
- **A Session** that is [Needs input or Ready](sessions.md#waiting-on-you). It opens its [Terminal](terminal.md#terminal). Sessions in any other state are not listed.

With nothing waiting it says **Nothing needs you.**

The **Project** list above the section filters it to one Project. It shows all Projects until you choose one, and again after a reload.

The **Desk** button in the header carries the number of items, across all Projects whatever the filter, and none at zero. The **Sessions** button lists every live Session and carries no count.
