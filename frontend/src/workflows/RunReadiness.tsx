import { useRunReadiness } from './api'
import { ReadinessList } from './ReadinessList'

/** The short list of a Run's page: nothing where cdeck has nothing to say of the Run. */
export function RunReadiness({ runId, merged }: { runId: number; merged: boolean }) {
  const found = useRunReadiness(runId)
  if (found.error) {
    return (
      <p role="alert">Could not see whether this Run is ready to merge: {found.error.message}</p>
    )
  }
  return found.data ? <ReadinessList found={found.data} merged={merged} /> : null
}
