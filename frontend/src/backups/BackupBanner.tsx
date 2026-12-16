import { useBackupStatus } from './api'
import { backupMessage } from './backupMessage'

/** Tells you the daily backup failed, and why, until one succeeds. */
export function BackupBanner() {
  const message = backupMessage(useBackupStatus().data?.failure)
  if (!message) return null
  return (
    <p role="alert" className="board-alert backup-alert">
      {message}
    </p>
  )
}
