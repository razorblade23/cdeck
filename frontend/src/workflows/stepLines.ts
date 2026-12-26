/** What the Run page says of a Step: the outline, the Steps reached, Combine, Merge and Accept. */
// The `.ts` extension lets node's test runner load this file.
import { methodWords } from '../projects/merging.ts'
import { taskNumber } from '../tasks/taskNumber.ts'
import { localTime } from './attemptLines.ts'

export type OutlineSource = {
  key: string
  type: string
  detail: string | null
  branches: { name: string; steps: OutlineSource[] }[]
}

/** A line of the Step outline: a Step, or the name of a Condition's branch. */
export type OutlineRow = {
  depth: number
  key: string
  type: string
  detail: string | null
  /** Set on the line that names a branch. */
  branch?: string
}

/** The Steps in order, each Condition followed by its branches, a level deeper each. */
export function outlineRows(steps: OutlineSource[], depth = 0): OutlineRow[] {
  return steps.flatMap((step) => [
    { depth, key: step.key, type: step.type, detail: step.detail },
    ...step.branches.flatMap((branch) => [
      { depth: depth + 1, key: step.key, type: 'branch', detail: null, branch: branch.name },
      ...outlineRows(branch.steps, depth + 2),
    ]),
  ])
}

type StepSource = { key: string; state: string; type?: string; skip_reason?: string | null }

/**
 * Whether the Run page shows a Skipped step: only a Merge step that says why it was Skipped, as
 * the user needs to know that nothing was merged. Any other Skipped step was passed by a Condition.
 */
const skippedWithReason = (step: StepSource) =>
  step.state === 'skipped' && step.type === 'merge' && !!step.skip_reason

/**
 * The Steps the Run reached, in order: one a Condition passed by (Skipped) was not reached. A
 * Merge step that skipped itself with a reason was reached, and is kept.
 */
export function reachedSteps<T extends StepSource>(steps: T[]): T[] {
  return steps.filter((step) => step.state !== 'skipped' || skippedWithReason(step))
}

/**
 * The Steps of the Workflow the Run did not reach, in the order of its file: those on a branch a
 * Condition did not take, and those a Run that ended early never came to. The Run page shows them
 * only when asked.
 */
export function stepsNotReached(steps: StepSource[], outline: OutlineSource[]): OutlineRow[] {
  const reached = new Set(reachedSteps(steps).map((step) => step.key))
  return outlineRows(outline).filter((row) => row.branch === undefined && !reached.has(row.key))
}

/** What the Run page says of a Combine step that Completed: the branch and what it holds. */
type CombineView = { branch: string; combined: string[]; leftOut: string[] }

type BranchSource = { type: string; branch?: string | null; took_otherwise?: boolean }

/**
 * The branch a Condition took, the case it matched or `otherwise`; null for any other step, and
 * for a Condition that took none (Skipped or Failed).
 */
export function branchTaken(step: BranchSource): string | null {
  if (step.type !== 'condition') return null
  return step.took_otherwise ? 'otherwise' : (step.branch ?? null)
}

type OutputSource = {
  type: string
  state?: string
  output?: { [key: string]: unknown } | null
  checks_wait_started_at?: string | null
}

type CombineEntry = { issue_number?: number | null; task_number?: number | null; title?: string }

/** A Linked Task as `#12 title`, a Local one as `T-3 title`, as the Combine step's own text says. */
export const combineLine = (c: CombineEntry) => {
  const number =
    c.issue_number != null ? `#${c.issue_number}` : c.task_number != null ? taskNumber(c.task_number) : ''
  return `${number} ${c.title ?? ''}`.trim()
}

/**
 * The branch a Combine step merged onto, the Child Tasks it combined and the ones it left out, each
 * as `#number title`, or `T-id title` for a Local Task; null for any other step, and for a Combine step with no result yet.
 */
export function combineView(step: OutputSource): CombineView | null {
  const output = step.output
  if (step.type !== 'combine' || !output || typeof output.branch !== 'string') return null
  const lines = (list: unknown) => (Array.isArray(list) ? list.map(combineLine) : [])
  return {
    branch: output.branch,
    combined: lines(output.combined),
    leftOut: lines(output.left_out),
  }
}

type ResolutionEntry = CombineEntry & { files?: string[]; other_files?: string[] }

/** The Conflicts an Agent resolved in a Combine step, a line each; none for any other step. */
export function resolvedLines(step: OutputSource): string[] {
  const resolved = step.type === 'combine' ? step.output?.resolved : null
  if (!Array.isArray(resolved)) return []
  return resolved.map((entry: ResolutionEntry) => {
    const others = entry.other_files ?? []
    return (
      `${combineLine(entry)}: ${(entry.files ?? []).join(', ')}` +
      (others.length > 0 ? `; also changed ${others.join(', ')}` : '')
    )
  })
}

/**
 * What the Run page calls a step: the kind it is, or what it does for those cdeck supplies:
 * `cdeck:blockers` (and `cdeck:blockers:2` of a Retry) and the step that resolves a Conflict when
 * you ask.
 */
export const stepLabel = (step: { key: string; type: string }) => {
  if (step.type === 'resolve') return 'Resolving the Conflict'
  return step.type === 'blockers' || step.key.startsWith('cdeck:blockers') ? 'Merging blockers' : step.type
}

/** What an Attempt of a Combine step, or of the step that merges a Child Run's blockers, is for, in words; null for an Attempt of any other step. */
export const mergeLine = (merge: { child_branch: string; files: string[] } | null | undefined) =>
  merge ? `Resolves the Conflict of merging ${merge.child_branch}, in: ${merge.files.join(', ')}` : null

/** What the Run page says of a Merge step that merged: the Pull request, the commit and the method. */
type MergeView = { pullRequest: string; commit: string; method: string }

/**
 * The Pull request a Merge step merged, the merge commit (short) and the method, in words; null
 * for any other step and for a Merge step that has merged nothing (Skipped, Failed, waiting).
 */
export function mergeView(step: OutputSource): MergeView | null {
  const output = step.output
  if (step.type !== 'merge' || !output || typeof output.pull_request !== 'string') return null
  // A step that waited for checks keeps the Pull request it was to merge, however it ended. Only a
  // merge has an entry for its commit, which is null where GitHub could not be read back.
  if (!('merge_commit' in output)) return null
  const commit = typeof output.merge_commit === 'string' ? output.merge_commit.slice(0, 7) : ''
  const method = typeof output.method === 'string' ? output.method : ''
  return { pullRequest: output.pull_request, commit, method: methodWords(method) }
}

/**
 * What the Run page says of a Merge step that waits for the checks of the commit it will merge:
 * that it waits and since when, or null for any other step and for one that does not wait.
 */
export function checksWaitLine(
  step: OutputSource,
  formatTime: (utc: string) => string = localTime,
): string | null {
  if (step.type !== 'merge' || step.state !== 'running' || !step.checks_wait_started_at) return null
  return `waiting for checks since ${formatTime(step.checks_wait_started_at)}`
}

/** The number of a Pull request from its URL (`.../pull/12`), or the URL itself if it has none. */
export const pullRequestName = (url: string) => {
  const found = /\/pull\/(\d+)/.exec(url)
  return found ? `Pull request #${found[1]}` : 'Pull request'
}

type RefChangeSource = { ref: string; old: string | null; new: string | null }

/** One ref's change as the dock lists it: what happened to it, and its old and new value. */
type RefChangeLine = {
  ref: string
  kind: 'created' | 'deleted' | 'moved'
  old: string | null
  new: string | null
}

/** What Accept shows: the Step it carries the Run past and each ref that changed. */
export type AcceptOffer = { stepKey: string; changes: RefChangeLine[]; note: string | null }

/**
 * Accept is offered only for a Run whose Step failed solely because branches or tags changed (the
 * reason `refs_changed`): not for a change of nested Agent configuration, nor for any other
 * failure. Whether it is, is the backend's to say (`can_accept`), as a Combine step's merges were
 * put back as it failed; `accept_note` is what it adds about Accepting. Null otherwise.
 */
export function acceptOffer(run: {
  state: string
  steps: {
    key: string
    type?: string
    state: string
    failure_reason?: string | null
    ref_changes?: RefChangeSource[] | null
    can_accept?: boolean
    accept_note?: string | null
  }[]
}): AcceptOffer | null {
  if (run.state !== 'failed') return null
  // The last failed Step ended the Run: an earlier one, such as a description step, let it go on.
  const step = run.steps.findLast((s) => s.state === 'failed')
  if (!step || !step.can_accept) return null
  if (step.failure_reason !== 'refs_changed' || !step.ref_changes?.length) return null
  return {
    stepKey: step.key,
    note: step.accept_note ?? null,
    changes: step.ref_changes.map((change) => ({
      ref: change.ref,
      kind: change.old === null ? 'created' : change.new === null ? 'deleted' : 'moved',
      old: change.old,
      new: change.new,
    })),
  }
}
