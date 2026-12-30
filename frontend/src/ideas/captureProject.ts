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

/** Why the Idea was not saved. `fetch` throws a TypeError where cdeck can't be reached at all. */
export function captureFailure(error: Error): string {
  const reason =
    error instanceof TypeError ? "cdeck can't be reached. Try again." : error.message
  return `Could not save the Idea: ${reason}`
}
