import { useBoard } from '../tasks/api'

/** Shows how many open Ideas are tied to the Project; clicking opens the Inbox. */
export function IdeaBadge({ projectId, onOpen }: { projectId: number; onOpen: () => void }) {
  const board = useBoard(projectId)
  if (!board.data) return null
  return (
    <button onClick={onOpen} aria-label={`${board.data.open_idea_count} open ideas`}>
      Ideas: {board.data.open_idea_count}
    </button>
  )
}
