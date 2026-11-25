import { useState } from 'react'
import { useBoard, useSyncProject } from './api'

/** The board header's Sync part: "Sync now", when the Project was last synced and any error. */
export function SyncNow({ projectId }: { projectId: number }) {
  const status = useBoard(projectId).data?.sync_status
  const sync = useSyncProject(projectId)
  const lastSyncedAt = status?.last_synced_at ?? null
  const [syncedAtRequest, setSyncedAtRequest] = useState(lastSyncedAt)
  // A request that failed outright saved nothing, so its message wins over the saved one, until
  // a newer Sync has succeeded.
  const requestError = lastSyncedAt === syncedAtRequest ? sync.error?.message : undefined
  const error = requestError ?? status?.last_error ?? null

  function syncNow() {
    setSyncedAtRequest(lastSyncedAt)
    sync.mutate()
  }

  return (
    <>
      <button disabled={!status || sync.isPending} onClick={syncNow}>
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
