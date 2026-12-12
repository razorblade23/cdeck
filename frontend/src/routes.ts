/** The paths of the app's pages that carry an id. Pure, so they are tested. */

const RUN_PATH = /^\/runs\/(\d+)\/?$/

/** The path of a Run's own page. */
export const runPath = (runId: number) => `/runs/${runId}`

/** The id of the Run the path asks for, or null for another path. */
export function runIdOfPath(path: string): number | null {
  const match = RUN_PATH.exec(path)
  if (!match) return null
  const id = Number(match[1])
  return Number.isSafeInteger(id) && id > 0 ? id : null
}
