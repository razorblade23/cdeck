import { useEffect, useState } from 'react'
import { useBoard, useSyncProject } from './api'

/** The board header's Sync part: "Sync now", when the Project was last synced and any error. */
export function SyncNow({ projectId }: { projectId: number }) {
  const status = useBoard(projectId).data?.sync_status
  const sync = useSyncProject(projectId)
  const lastSyncedAt = status?.last_synced_at ?? null
  const lastError = status?.last_error ?? null
  const [atRequest, setAtRequest] = useState({ lastSyncedAt, lastError })
  // A request that failed outright saved nothing, so its message wins over the saved one, until
  // a newer Sync has saved its outcome: a success, or another error.
  const superseded =
    lastSyncedAt !== atRequest.lastSyncedAt ||
    (lastError !== null && lastError !== atRequest.lastError)
  const error = (superseded ? undefined : sync.error?.message) ?? lastError

  // Forgotten for good, so it can't come back if the saved status later reads as it did before.
  const { isError, reset } = sync
  useEffect(() => {
    if (superseded && isError) reset()
  }, [superseded, isError, reset])

  function syncNow() {
    setAtRequest({ lastSyncedAt, lastError })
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
        <p role="alert" style={{ color: 'crimson', overflowWrap: 'anywhere' }}>
          Sync failed: {error}
        </p>
      )}
    </>
  )
}
