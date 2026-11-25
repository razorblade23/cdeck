import { useSyncProject } from './api'

/** The "Sync now" button, with the error of a Sync that failed on this click. */
export function SyncNow({ projectId }: { projectId: number }) {
  const sync = useSyncProject(projectId)
  const error = sync.error?.message ?? sync.data?.last_error ?? null
  return (
    <>
      <button disabled={sync.isPending} onClick={() => sync.mutate()}>
        {sync.isPending ? 'Syncing…' : 'Sync now'}
      </button>
      {error && (
        <p role="alert" style={{ color: 'crimson' }}>
          Sync failed: {error}
        </p>
      )}
    </>
  )
}
