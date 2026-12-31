/**
 * The Project of quick capture, which can open before the Projects are there: undefined until you
 * choose one or there is a default, and then it stays. `null` is "No project", as you chose it.
 * No default is taken while the Idea is `saving`, as what is shown would differ from what is sent.
 */
export function captureProject(
  settled: number | null | undefined,
  defaultId: number | null,
  saving: boolean,
): number | null | undefined {
  if (settled !== undefined || defaultId === null || saving) return settled
  return defaultId
}

/**
 * Why the Idea was not saved. `fetch` throws a TypeError where cdeck can't be reached at all, and a
 * TimeoutError where the time limit passed, when cdeck may have saved the Idea all the same.
 */
export function captureFailure(error: Error): string {
  let reason = error.message
  if (error instanceof TypeError) reason = "cdeck can't be reached. Try again."
  if (error.name === 'TimeoutError') {
    reason = "cdeck didn't answer in time. It may still have saved it: check the Inbox first."
  }
  return `Could not save the Idea: ${reason}`
}
