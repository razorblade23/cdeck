import type { components } from '../api/schema'

/** Where a Task's Pull request stands, as the backend reports it. */
export type PullRequestState = components['schemas']['PullRequestRead']

/** What a Task offers about its Pull request: nothing, its link, the action with why it can't be taken, or the action. */
export type PullRequestOffer =
  | { kind: 'hidden' }
  | { kind: 'link'; url: string }
  | { kind: 'disabled'; reason: string }
  | { kind: 'open' }

/** The offer for a Task's Pull request state; nothing until the state is known. */
export function pullRequestOffer(state: PullRequestState | undefined): PullRequestOffer {
  if (!state || !state.available) return { kind: 'hidden' }
  if (state.url) return { kind: 'link', url: state.url }
  if (state.disabled_reason) return { kind: 'disabled', reason: state.disabled_reason }
  return { kind: 'open' }
}

/** What the dialog sends: the title without stray space around it, and the body as written. */
export function pullRequestRequest(title: string, body: string): { title: string; body: string } {
  return { title: title.trim(), body }
}

/** Whether the dialog may confirm: a Pull request needs a title. */
export function canOpenPullRequest(title: string): boolean {
  return title.trim() !== ''
}
