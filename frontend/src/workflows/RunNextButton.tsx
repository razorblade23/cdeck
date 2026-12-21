import { IconButton } from '../IconButton'
import type { Task } from '../tasks/api'
import { useTrackPicks } from './api'
import { openRunNext } from './overlays'
import { nextButton, nextButtonLabel } from './runNext'

/**
 * **▷ Run Next** at the head of the Next Column: how many of its Tasks it can run, and a dialog
 * that lists them to confirm. Disabled, with its reason in the tooltip, where none can be run.
 */
export function RunNextButton({
  projectId,
  cards,
}: {
  projectId: number
  cards: Pick<Task, 'id' | 'has_unfinished_run' | 'child_progress'>[]
}) {
  const picks = useTrackPicks(projectId)
  const { count, reason } = nextButton(cards, picks.data)
  return (
    <IconButton
      label="Run Next"
      detail={reason ?? 'Run the Tasks in Next, each as its own ▷ Run would, after one confirmation'}
      disabled={reason !== null}
      onClick={() => openRunNext({ projectId })}
    >
      {nextButtonLabel(count)}
    </IconButton>
  )
}
