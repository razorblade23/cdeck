import { useReleaseClaim, type Task } from './api'
import { claimLine } from './claims.ts'

/** The Task panel's note of whose Claim the Task is under, with a button for you to release it. */
export function ClaimSection({ task }: { task: Task }) {
  const release = useReleaseClaim(task.id)
  const line = claimLine(task)
  if (line === null) return null
  return (
    <section aria-label="Claim" style={{ display: 'grid', gap: '0.4rem' }}>
      <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'baseline' }}>
        <small role="status" style={{ flex: 1 }}>
          {line}
        </small>
        <button type="button" disabled={release.isPending} onClick={() => release.mutate()}>
          Release
        </button>
      </div>
      {release.error && <small role="alert">{release.error.message}</small>}
    </section>
  )
}
