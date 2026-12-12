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

/** The path of the Desk, where the app opens. */
export const DESK_PATH = '/'
/** The path of the Board. */
export const BOARD_PATH = '/board'

/** The path of the Workflows page. */
export const WORKFLOWS_PATH = '/workflows'

const WORKFLOWS_PATH_PATTERN = /^\/workflows\/?$/

/** Whether the path asks for the Workflows page. */
export const isWorkflowsPath = (path: string) => WORKFLOWS_PATH_PATTERN.test(path)

const BOARD_PATH_PATTERN = /^\/board\/?$/

/** Whether the path asks for the Board. */
export const isBoardPath = (path: string) => BOARD_PATH_PATTERN.test(path)

/** Whether the path asks for the Desk: `/` itself, and any path the app has no page for. */
export function isDeskPath(path: string) {
  return (
    path === DESK_PATH ||
    !(isBoardPath(path) || runIdOfPath(path) !== null || OTHER_PAGES.some((page) => page.test(path)))
  )
}

// The pages of the app with a path of their own, besides the Board and a Run's page.
const OTHER_PAGES = [/^\/focus\/?$/, WORKFLOWS_PATH_PATTERN, /^\/tasks\/\d+\/terminal\/?$/]
