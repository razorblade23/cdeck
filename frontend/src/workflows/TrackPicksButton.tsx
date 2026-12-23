import { BOARD_PATH, navigate } from '../navigation'
import { openProjectTrackPicks } from './overlays'

/** Opens the Project's Tracks, which are in its edit form on the board. */
export function TrackPicksButton({ projectId }: { projectId: number }) {
  return (
    <button
      type="button"
      onClick={() => {
        if (navigate(BOARD_PATH)) openProjectTrackPicks(projectId)
      }}
    >
      Tracks
    </button>
  )
}
