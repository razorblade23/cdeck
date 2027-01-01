/**
 * The take-on reading of a Linked Task in Intake (ADR-0082) may be answered from the Issue and
 * Comments cdeck kept. It is shown as it is, usable, and checked against GitHub behind it: a newer
 * text then takes its place, and a check that fails leaves it.
 */
import type { QueryClient } from '@tanstack/react-query'

type Reading = { kept: boolean }

/**
 * The two queries of the reading under `key`: `sheet`, what the panel shows, and `check`, which
 * runs while that is kept text and puts what it read in its place.
 *
 * Text already read from GitHub is read from there again, as by Refresh Comments; with nothing
 * read yet, or kept text, cdeck may answer from what it kept.
 */
export function keptTextQueries<T extends Reading>({
  client,
  key,
  taskId,
  get,
}: {
  client: QueryClient
  key: readonly unknown[]
  taskId: number
  get: (path: string) => Promise<T>
}) {
  const path = `/tasks/${taskId}/take-on`
  const options = {
    staleTime: 0,
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  } as const
  return {
    sheet: {
      ...options,
      queryKey: key,
      queryFn: () => {
        const held = client.getQueryData<T>(key)
        return get(held && !held.kept ? `${path}?check=true` : path)
      },
    },
    check: (sheet: { data?: T; isPlaceholderData: boolean }) => ({
      ...options,
      queryKey: [...key, 'check'],
      enabled: sheet.data?.kept === true && !sheet.isPlaceholderData,
      queryFn: async () => {
        try {
          const found = await get(`${path}?check=true`)
          // Only into a reading still there, so that none is left for a later opening.
          client.setQueryData<T>(key, (before) => before && found)
          return found
        } catch (error) {
          // Nothing is kept of a closed Issue, so reading again is refused as for any such.
          if ((error as { reason?: string }).reason === 'issue_not_open') {
            void client.invalidateQueries({ queryKey: key, exact: true })
          }
          throw error
        }
      },
    }),
  }
}

/**
 * Whether reading GitHub again, as by Refresh Comments, is the check once more: while what is shown
 * is kept text. Reading the sheet would answer with that text again, and check nothing.
 */
export function readsAgainByCheck(sheet: {
  data?: Reading
  isPlaceholderData: boolean
  error: Error | null
}): boolean {
  return sheet.data?.kept === true && !sheet.isPlaceholderData && !sheet.error
}

/** What is said under a kept text that could not be checked; null if there is nothing to say. */
export function uncheckedLine(
  sheet: { data?: Reading; isPlaceholderData: boolean; error: Error | null },
  check: { error: Error | null; isFetching: boolean },
): string | null {
  if (!sheet.data?.kept || sheet.isPlaceholderData || sheet.error) return null
  if (check.isFetching || !check.error) return null
  if ((check.error as { reason?: string }).reason === 'issue_not_open') return null
  return `Could not check this text against GitHub: ${check.error.message}`
}
