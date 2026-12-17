/** What Edit project offers for a Project's Merge method, from what the repository allows. */

export const MERGE_METHODS = ['merge', 'squash', 'rebase'] as const
export type MergeMethod = (typeof MERGE_METHODS)[number]

export const METHOD_LABELS: Record<MergeMethod, string> = {
  merge: 'Merge commit',
  squash: 'Squash and merge',
  rebase: 'Rebase and merge',
}

export type MethodOption = { value: MergeMethod; label: string }

export type MethodChoice = {
  options: MethodOption[]
  /** The saved method is one the repository no longer allows; it is still shown, as such. */
  savedNotAllowed: boolean
  /** Said under the choice, or null. */
  note: string | null
}

function isMethod(value: string): value is MergeMethod {
  return (MERGE_METHODS as readonly string[]).includes(value)
}

/** A merge method in words, as the Merge dialog says it. */
export function methodWords(method: string): string {
  return isMethod(method) ? METHOD_LABELS[method] : method
}

/**
 * The options to show: the methods the repository allows, in the usual order, and the saved one
 * even if it is no longer allowed (marked, so that it isn't lost silently). `asked` is false where
 * GitHub could not be asked: all three are then offered and GitHub decides at the merge.
 */
export function methodChoice(saved: string, allowed: readonly string[], asked: boolean): MethodChoice {
  const offered = MERGE_METHODS.filter((method) => allowed.includes(method))
  const savedNotAllowed = isMethod(saved) && !offered.includes(saved)
  const options = MERGE_METHODS.filter((method) => offered.includes(method) || method === saved).map(
    (value) => ({
      value,
      label:
        value === saved && savedNotAllowed
          ? `${METHOD_LABELS[value]} (no longer allowed)`
          : METHOD_LABELS[value],
    }),
  )
  let note: string | null = null
  if (savedNotAllowed) {
    note = `The repository no longer allows ${METHOD_LABELS[saved as MergeMethod].toLowerCase()}. The Merge dialog starts at ${METHOD_LABELS[offered[0] ?? 'merge'].toLowerCase()} instead; choose another here to stop seeing this.`
  } else if (!asked) {
    note =
      'GitHub could not be asked which methods the repository allows, so all three are offered. GitHub decides at the merge.'
  }
  return { options, savedNotAllowed, note }
}
