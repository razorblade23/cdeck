import type { components } from '../api/schema'
import { UPDATE_COPIES_URL } from '../docsSite.ts'

/** Whether a Run is ready to merge, as far as known (ADR-0073). */
export type Readiness = components['schemas']['ReadinessRead']

export type ReadinessView = {
  /** The verdict, with its reason where the Run is not ready; `tone` colours it. */
  head: { text: string; tone: 'ready' | 'not-ready' | null }
  lines: string[]
  /** The findings that are still open or that you overruled. */
  named: string[]
}

const NAMED_COMMITS = 3

const UNNAMED_REVIEW = "This Workflow doesn't say which step reviews the work."
const UNNAMED_TEST = "This Workflow doesn't say which step tests the work."

/** The public page a line of the list links to, or null. */
export function lineDocsUrl(line: string): string | null {
  return line === UNNAMED_REVIEW || line === UNNAMED_TEST ? UPDATE_COPIES_URL : null
}

/** A reason as a page says it: it is written for Notes too, and no page shows Markdown here. */
export function plainReason(reason: string): string {
  return reason.replaceAll('`', '')
}

function head(found: Readiness, merged: boolean): ReadinessView['head'] {
  if (found.moved) {
    const count = found.commits_since_verdict
    const made = !count
      ? 'Commits were made'
      : `${count} ${count === 1 ? 'commit was' : 'commits were'} made`
    return { text: `${made} since this Run was judged, so the verdict no longer holds.`, tone: null }
  }
  if (found.ready === true) {
    return { text: merged ? 'Was ready to merge' : 'Ready to merge', tone: 'ready' }
  }
  if (found.ready === false) {
    const reason = plainReason(found.reason ?? '')
    return { text: `Not ready to merge: ${reason}`, tone: 'not-ready' }
  }
  return { text: 'Not judged', tone: null }
}

function reviewLine(review: NonNullable<Readiness['reviews']>[number]): string {
  if (review.why === 'never_ran') return `Review: not needed (${review.step} never had to run).`
  const name = `${review.step}.${review.field}`
  const said = review.value === null ? `${name} has no value` : `${name} is ${review.value}`
  const came =
    review.why === 'overruled' ? 'overruled by you' : review.holds ? 'passed' : 'not passed'
  return `Review: ${came} (${said}).`
}

function testLine(found: Readiness, test: NonNullable<Readiness['test']>): string {
  const name = `${test.step}.${test.field}`
  const said = test.value === null ? `${name} has no value` : `${name} is ${test.value}`
  if (!test.holds) return `Tests: not passed (${said}).`
  // Once a commit was made since, a pass holds for the older commit only.
  const on = found.moved && test.commit ? ` on ${test.commit.slice(0, 12)}` : ''
  return `Tests: passed${on} (${said}).`
}

function commitsLine(commits: NonNullable<Readiness['commits_since_review']>): string {
  if (commits.length === 0) return 'Commits since the review: none.'
  const subjects = commits.slice(0, NAMED_COMMITS).map((c) => c.subject)
  const more = commits.length - subjects.length
  if (more > 0) subjects.push(`and ${more} more`)
  return `Commits since the review: ${commits.length} (${subjects.join('; ')}).`
}

function countsLine(counts: Readiness['findings']): string | null {
  const said = (['open', 'fixed', 'rejected', 'deferred', 'overruled'] as const)
    .filter((state) => counts[state] > 0)
    .map((state) => `${counts[state]} ${state}`)
  return said.length === 0 ? null : `Findings: ${said.join(', ')}.`
}

/**
 * The short list of the Run page and the Merge dialog: the verdict and its reason first, then
 * review, tests, Verify commands and the commits since the review. `withFindings` adds the
 * findings in one line, for where they have no section of their own. `merged`: the Run has merged
 * the work itself.
 */
export function readinessView(
  found: Readiness,
  withFindings: boolean,
  merged = false,
): ReadinessView {
  const lines: string[] = []
  if (!found.names_review) lines.push(UNNAMED_REVIEW)
  lines.push(...(found.reviews ?? []).map(reviewLine))
  if (!found.names_test) lines.push(UNNAMED_TEST)
  if (found.test) lines.push(testLine(found, found.test))
  const verify = found.verify === 'none' ? 'none ran' : found.verify
  lines.push(`Verify commands: ${verify}.`)
  if (found.commits_since_review) lines.push(commitsLine(found.commits_since_review))
  if (found.default_moved_on) {
    lines.push(
      'The default branch has moved on without a Conflict. Nothing was tested again on top of it.',
    )
  }
  const counts = withFindings ? countsLine(found.findings) : null
  if (counts) lines.push(counts)
  const named = withFindings
    ? found.named.map(
        (f) => `${f.overruled ? 'Overruled by you' : 'Open'}: ${f.step} #${f.number} ${f.title}`,
      )
    : []
  return { head: head(found, merged), lines, named }
}

/** Whether the Merge dialog's button says **Merge anyway**: the Run is not ready to merge. */
export function mergesAnyway(found: Readiness | null | undefined): boolean {
  return found?.ready === false
}
