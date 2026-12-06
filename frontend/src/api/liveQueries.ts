/** Which queries are read again when the server says something changed. */

// The `.ts` extension lets node's test runner load this file.
import { FILE_KEY } from '../workflows/fileRequests.ts'

/**
 * Not those of the Workflow file being edited, which would take the place of what you type, nor
 * those under `others`, which are read again only when you ask.
 */
export const readOnChange = (queryKey: readonly unknown[], others: readonly string[]) =>
  queryKey[0] !== FILE_KEY && !others.some((key) => key === queryKey[0])
