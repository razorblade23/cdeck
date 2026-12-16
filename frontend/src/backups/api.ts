import { useQuery } from '@tanstack/react-query'
import { apiGet } from '../api/client'
import type { components } from '../api/schema'

export type BackupStatus = components['schemas']['BackupStatusRead']

/** Whether the last backup of the database failed. Read again whenever the server says something changed. */
export function useBackupStatus() {
  return useQuery({
    queryKey: ['backups', 'status'],
    queryFn: () => apiGet<BackupStatus>('/backups/status'),
  })
}
