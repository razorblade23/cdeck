import type { components } from '../api/schema'

/** Where a Task's Pull request stands, as the backend reports it. */
export type PullRequestState = components['schemas']['PullRequestRead']

/** What the Merge dialog is shown: the findings, the checks, the methods and what to fill in. */
export type MergeAssessment = components['schemas']['MergeAssessmentRead']

/** What a press of **Let an Agent resolve it** answers: the Run it began. */
export type ResolveStarted = components['schemas']['ResolveRead']

/** What a press of Merge answers. */
export type MergeResult = components['schemas']['MergeRead']

/**
 * What a Task offers about its Pull request: nothing, or the button that opens the dialog, which
 * may be disabled with its reason, with the link of the open Pull request beside it where there is one.
 */
export type PullRequestOffer =
  | { kind: 'hidden' }
  | { kind: 'open'; url: string | null }
  | { kind: 'disabled'; url: string | null; reason: string }

/** The offer for a Task's Pull request state; nothing until the state is known. */
export function pullRequestOffer(state: PullRequestState | undefined): PullRequestOffer {
  if (!state || !state.available) return { kind: 'hidden' }
  if (state.disabled_reason) {
    return { kind: 'disabled', url: state.url, reason: state.disabled_reason }
  }
  return { kind: 'open', url: state.url }
}

/** What the dialog sends to open a draft: the title without stray space around it, and the body as written. */
export function pullRequestRequest(title: string, body: string): { title: string; body: string } {
  return { title: title.trim(), body }
}

/** Whether the dialog may open a draft: a Pull request needs a title. */
export function canOpenPullRequest(title: string): boolean {
  return title.trim() !== ''
}

/** The findings of an assessment, told apart: those that refuse a press, and the warnings. */
export function splitFindings(assessment: MergeAssessment): {
  refusals: string[]
  warnings: string[]
} {
  return {
    refusals: assessment.findings.filter((f) => f.refuses).map((f) => f.message),
    warnings: assessment.findings.filter((f) => !f.refuses).map((f) => f.message),
  }
}

/** The state of the checks, in words. */
export function checksLine(assessment: MergeAssessment): string {
  if (!assessment.pull_request_url) {
    return 'Checks: none yet. There is no Pull request, so no checks have run.'
  }
  if (assessment.checks_unread) return 'Checks: GitHub could not be asked, so they are not known.'
  switch (assessment.checks) {
    case 'none':
      return 'Checks: none. The Pull request has no checks.'
    case 'running':
      return 'Checks: still running.'
    case 'passed':
      return 'Checks: all passed.'
    case 'failed':
      return 'Checks: at least one failed.'
    default:
      return 'Checks: not known.'
  }
}

/** What the dialog is for, as far as the assessment says. */
export type MergeMode = 'refused' | 'finish' | 'merge-open' | 'merge-new' | 'merge-local'

/**
 * `finish`: GitHub merged this head already, so a press only finishes the Task. `merge-open`: the
 * open Pull request is merged as it is. `merge-new`: one is opened ready, from the title and body.
 * `merge-local`: a Project with no GitHub repo, where git merges the branch (ADR-0050).
 */
export function mergeMode(assessment: MergeAssessment): MergeMode {
  if (assessment.merged_url) return 'finish'
  if (assessment.refusal || !assessment.head) return 'refused'
  if (assessment.local) return 'merge-local'
  return assessment.pull_request_url ? 'merge-open' : 'merge-new'
}

/** Why Merge is disabled, if it is. */
export function mergeRefusal(assessment: MergeAssessment): string | null {
  if (assessment.merged_url) return null
  if (assessment.refusal) return assessment.refusal
  if (!assessment.head) return 'The branch of this Task could not be read.'
  return null
}

/**
 * What the dialog offers beside a Conflict with the default branch: **Let an Agent resolve it**, or
 * why not (ADR-0068). Null where the branch does not conflict.
 */
export function resolveOffer(
  assessment: MergeAssessment,
): { offered: true } | { offered: false; why: string } | null {
  const offer = assessment.resolve
  if (!offer || assessment.merged_url) return null
  return offer.offered ? { offered: true } : { offered: false, why: offer.message ?? '' }
}

/** The warning where the branch holds a Resolution that nothing tested; null otherwise. */
export function notTestedLine(assessment: MergeAssessment): string | null {
  if (assessment.merged_url || assessment.resolution_tested !== false) return null
  return 'Not tested: nothing tested the Resolution an Agent made on this branch. Look at it before you merge.'
}

/** Whether a draft may be opened: no Pull request is open or merged, and nothing makes the branch unavailable. */
export function canOpenDraft(assessment: MergeAssessment, title: string): boolean {
  if (assessment.local || assessment.pull_request_url || assessment.merged_url) return false
  if (assessment.findings.some((f) => f.code === 'unavailable')) return false
  return canOpenPullRequest(title)
}

/** The merge method to use: the one chosen if the repository allows it, else its default. */
export function chosenMethod(assessment: MergeAssessment, chosen: string | null): string {
  if (chosen && assessment.methods.includes(chosen)) return chosen
  return assessment.default_method
}

/** Whether Merge may be pressed: the assessment allows it, and a new Pull request has a title. */
export function canMerge(assessment: MergeAssessment, title: string): boolean {
  const mode = mergeMode(assessment)
  if (mode === 'refused') return false
  if (mode === 'merge-new') return title.trim() !== ''
  return true
}

/** What a press of Merge sends. Title and body only count where a Pull request is opened. */
export function mergeRequest(
  assessment: MergeAssessment,
  title: string,
  body: string,
  chosen: string | null,
): { title: string; body: string; method?: string; expected_head: string } {
  const opening = mergeMode(assessment) === 'merge-new'
  // A merge made with git has no title, description or method.
  const method = assessment.local ? {} : { method: chosenMethod(assessment, chosen) }
  return {
    title: opening ? title.trim() : '',
    body: opening ? body : '',
    ...method,
    expected_head: assessment.head ?? '',
  }
}

/** The reasons of a refusal after which what the dialog shows is out of date, so it is read again. */
const STALE_AFTER = new Set([
  'branch_moved',
  'conflict',
  'wrong_base',
  'unavailable',
  // Of **Let an Agent resolve it**.
  'conflict_only_yours',
  'live_session',
  'no_conflict',
  'resolve_unavailable',
  'run_unfinished',
  'worktree_dirty',
])

/** Whether the refusal means the assessment shown is stale. */
export function needsLookingAgain(reason: string | undefined): boolean {
  return reason !== undefined && STALE_AFTER.has(reason)
}

/** What the dialog says once a Merge went through: the note, if the Task was not finished. */
export function mergeOutcome(result: MergeResult): {
  done: boolean
  lines: string[]
} {
  const merged = result.url
    ? 'The Pull request is merged.'
    : `The branch is merged into ${result.target_branch ?? 'the default branch'}${
        result.pushed ? ' and pushed to origin' : ''
      }.`
  if (result.finished) return { done: true, lines: [merged, 'The Task is done.'] }
  return {
    done: false,
    lines: [merged, result.note ?? 'The Task is not done yet. The next Sync will finish it.'],
  }
}

/** The main button of the dialog, by what a press does and whether it is pending. */
export function mergeButtonLabel(mode: MergeMode, pending: boolean, anyway = false): string {
  if (mode === 'finish') return pending ? 'Finishing…' : 'Finish Task'
  if (pending) return 'Merging…'
  return anyway ? 'Merge anyway' : 'Merge'
}

/** How long a wait goes unremarked before the line says how long it has taken. */
const QUIET_SECONDS = 10

/** A line of what is under way, with the seconds it has taken once it takes long. */
function waitingLine(text: string, seconds: number): string {
  return seconds >= QUIET_SECONDS ? `${text} · ${seconds} s` : text
}

/** Where a merge made with git goes, in words: the branch, and the remote it is pushed to. */
export function localMergeLine(assessment: MergeAssessment): string {
  const target = assessment.target_branch ?? 'the default branch'
  if (assessment.pushes) {
    const host = assessment.remote_host ? ` (${assessment.remote_host})` : ''
    return `Merges the Task's branch into ${target} on origin${host} with a merge commit, and pushes it there. The Task's branch itself is not pushed. This cannot be taken back.`
  }
  return `Merges the Task's branch into ${target} in the main checkout with a merge commit. This cannot be taken back.`
}

/** What the dialog says while a press of Merge is under way, by what the press does. */
export function mergingLine(
  mode: MergeMode,
  draft: boolean,
  seconds: number,
  local: { target: string | null; pushes: boolean } = { target: null, pushes: false },
): string {
  if (mode === 'finish') return waitingLine('Finishing the Task…', seconds)
  if (mode === 'merge-local') {
    const target = local.target ?? 'the default branch'
    return waitingLine(local.pushes ? `Pushing ${target} to origin…` : `Merging into ${target}…`, seconds)
  }
  if (mode === 'merge-new') {
    return waitingLine(
      'Pushing the branch, opening the Pull request and merging it on GitHub…',
      seconds,
    )
  }
  return waitingLine(
    draft
      ? 'Marking the draft ready and merging it on GitHub…'
      : 'Merging the Pull request on GitHub…',
    seconds,
  )
}

/** What the dialog says while the Run that has an Agent resolve the Conflict is being started. */
export function resolvingLine(seconds: number): string {
  return waitingLine('Looking at the branch and starting the Run…', seconds)
}

/** What the dialog says while a draft is being opened. */
export function openingDraftLine(seconds: number): string {
  return waitingLine('Pushing the branch and opening a draft on GitHub…', seconds)
}
