# PROTOTYPE, throwaway (#212): Dispatch and the run inspector

Three structurally different ways to Dispatch a Workflow from a Task and to watch its Run, on the real
board with made-up data (`frontend/src/prototype/`). Nothing reaches the backend; a reload resets the Runs.

Run: `cd frontend && npm ci && npx vite`, open `/?variant=A|B|C`. The bar at the bottom switches variant
(←/→) and acts out following a Gate's Notification.

| | Dispatch | Run view | Needs-you surface |
|-|-|-|-|
| A | select and button in the Task panel | the Workflow's tree in the panel, Steps open in place | Card line only |
| B | dialog with outline and approved text | full page: Step outline beside Result/Log/Input tabs; phone: two screens | header "Runs · n need you" menu, Card pill |
| C | `▷ Workflow` on the Card, confirm | drawer, a timeline of what happened, action dock pinned at the bottom | header `◆ n` list, Card banner |

Seeded Runs cover: At a Gate (with the Issue-changed warning), Running (live log, denied tool calls),
Queued, Failed on the spend limit (Retry with raised limits), Failed on the branch and tag check
(each ref's old and new value, Accept), Completed on the needs-info branch, Cancelled, and refusals
(Local Task, Parallel Sessions off, invalid file).

**Verdict: C**, with B's Dispatch sheet (outline and approved text) in place of C's one-line confirm.
Not screenshotted: rendered only by the author's own browser, wide and phone.
