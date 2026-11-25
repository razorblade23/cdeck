import { useBoard, useSyncProject } from './api'

/** The board header's Sync part: "Sync now", when the Project was last synced and any error. */
export function SyncNow({ projectId }: { projectId: number }) {
  const status = useBoard(projectId).data?.sync_status
  const sync = useSyncProject(projectId)
  // A request that failed outright saved nothing, so its message wins over the saved one.
  const error = sync.error?.message ?? status?.last_error ?? null
  return (
    <>
      <button disabled={sync.isPending} onClick={() => sync.mutate()}>
        {sync.isPending ? 'Syncing…' : 'Sync now'}
      </button>
      {status && (
        <small style={{ marginLeft: 8, opacity: 0.7 }}>
          {status.last_synced_at ? (
            <>
              Last synced{' '}
              <time dateTime={status.last_synced_at}>
                {new Date(status.last_synced_at).toLocaleString()}
              </time>
            </>
          ) : (
            'Not synced yet'
          )}
        </small>
      )}
      {error && (
        <p role="alert" style={{ color: 'crimson' }}>
          Sync failed: {error}
        </p>
      )}
    </>
  )
}
