/** What the banner says of a failed backup, with its reason; nothing when the last one worked. */
export function backupMessage(failure: { reason: string } | null | undefined): string | null {
  if (!failure) return null
  return `The last backup of the database failed: ${failure.reason}`
}
