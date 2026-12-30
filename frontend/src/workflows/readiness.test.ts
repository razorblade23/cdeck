import assert from 'node:assert/strict'
import { existsSync } from 'node:fs'
import { test } from 'node:test'
import { DOCS_URL } from '../docsSite.ts'
import { lineDocsUrl, readinessView, type Readiness } from './readiness.ts'

// A Project of Go sources, whose Steps have names of its own and which has no tests of its own.
function readiness(more: Partial<Readiness> = {}): Readiness {
  return {
    run_id: 1,
    ready: true,
    code: null,
    reason: null,
    moved: false,
    commits_since_verdict: null,
    names_review: true,
    names_test: true,
    reviews: [{ step: 'look', field: 'verdict', value: 'clean', holds: true, why: 'said' }],
    test: { step: 'prove', field: 'result', value: 'passed', holds: true, commit: 'abcdef0123456789' },
    verify: 'passed',
    commits_since_review: [],
    default_moved_on: false,
    findings: { open: 0, fixed: 0, rejected: 0, deferred: 0, overruled: 0 },
    named: [],
    ...more,
  }
}

test('a ready Run says so, then the four lines', () => {
  const view = readinessView(readiness(), true)
  assert.deepEqual(view.head, { text: 'Ready to merge', tone: 'ready' })
  assert.deepEqual(view.lines, [
    'Review: passed (look.verdict is clean).',
    'Tests: passed (prove.result is passed).',
    'Verify commands: passed.',
    'Commits since the review: none.',
  ])
  assert.deepEqual(view.named, [])
})

test('the reason comes first where the Run is not ready', () => {
  const view = readinessView(
    readiness({
      ready: false,
      code: 'merge_not_tested',
      reason: '`prove.result` is `failed`.',
      reviews: [{ step: 'look', field: 'verdict', value: 'fix', holds: false, why: 'not_said' }],
      test: { step: 'prove', field: 'result', value: 'failed', holds: false, commit: null },
      verify: 'none',
      commits_since_review: null,
    }),
    true,
  )
  assert.deepEqual(view.head, {
    text: 'Not ready to merge: prove.result is failed.',
    tone: 'not-ready',
  })
  assert.deepEqual(view.lines, [
    'Review: not passed (look.verdict is fix).',
    'Tests: not passed (prove.result is failed).',
    'Verify commands: none ran.',
  ])
})

test('a commit made since ends the verdict, and the list shows as far as known', () => {
  const view = readinessView(
    readiness({
      ready: null,
      moved: true,
      commits_since_verdict: 1,
      commits_since_review: [{ commit: 'f00', subject: 'fix a typo' }],
    }),
    true,
  )
  assert.deepEqual(view.head, {
    text: '1 commit was made since this Run was judged, so the verdict no longer holds.',
    tone: null,
  })
  assert.equal(view.lines[1], 'Tests: passed on abcdef012345 (prove.result is passed).')
  assert.equal(view.lines.at(-1), 'Commits since the review: 1 (fix a typo).')
})

test('several commits are named up to three, and counted where git could not count them', () => {
  const commits = ['a', 'b', 'c', 'd', 'e'].map((subject) => ({ commit: subject, subject }))
  const view = readinessView(
    readiness({ ready: null, moved: true, commits_since_verdict: null, commits_since_review: commits }),
    false,
  )
  assert.match(view.head.text, /^Commits were made since/)
  assert.equal(view.lines.at(-1), 'Commits since the review: 5 (a; b; c; and 2 more).')
})

test('a Run that is not judged shows only what is known', () => {
  const view = readinessView(
    readiness({ ready: null, reviews: null, test: null, commits_since_review: null }),
    true,
  )
  assert.deepEqual(view.head, { text: 'Not judged', tone: null })
  assert.deepEqual(view.lines, ['Verify commands: passed.'])
})

test('a file without the keys gets the two lines', () => {
  const view = readinessView(
    readiness({ names_review: false, names_test: false, reviews: null, test: null }),
    true,
  )
  assert.deepEqual(view.lines.slice(0, 2), [
    "This Workflow doesn't say which step reviews the work.",
    "This Workflow doesn't say which step tests the work.",
  ])
})

test('each way a review holds is said', () => {
  const view = readinessView(
    readiness({
      reviews: [
        { step: 'pages', field: 'verdict', value: null, holds: true, why: 'never_ran' },
        { step: 'look', field: 'verdict', value: 'fix', holds: true, why: 'overruled' },
        { step: 'last', field: 'verdict', value: null, holds: false, why: 'not_said' },
      ],
    }),
    false,
  )
  assert.deepEqual(view.lines.slice(0, 3), [
    'Review: not needed (pages never had to run).',
    'Review: overruled by you (look.verdict is fix).',
    'Review: not passed (last.verdict has no value).',
  ])
})

test('the default branch having moved on is said, unless cdeck leaves it out for a Conflict', () => {
  const said = /default branch has moved on without a Conflict/
  assert.match(readinessView(readiness({ default_moved_on: true }), false).lines.at(-1)!, said)
  const conflict = readiness({ default_moved_on: null, ready: false, code: 'merge_conflict' })
  assert.doesNotMatch(readinessView(conflict, false).lines.join(' '), said)
})

test('findings are counted in one line, naming only open and overruled ones', () => {
  const found = readiness({
    findings: { open: 1, fixed: 2, rejected: 1, deferred: 0, overruled: 1 },
    named: [
      { step: 'look', number: 1, title: 'Total is wrong', overruled: false },
      { step: 'look', number: 4, title: 'Dates print wrong', overruled: true },
    ],
  })
  const view = readinessView(found, true)
  assert.equal(view.lines.at(-1), 'Findings: 1 open, 2 fixed, 1 rejected, 1 overruled.')
  assert.deepEqual(view.named, [
    'Open: look #1 Total is wrong',
    'Overruled by you: look #4 Dates print wrong',
  ])
  const without = readinessView(found, false)
  assert.doesNotMatch(without.lines.join(' '), /Findings/)
  assert.deepEqual(without.named, [])
})

test('the two lines about an unnamed step link to the page on updating a copy, no other line', () => {
  const view = readinessView(
    readiness({ names_review: false, names_test: false, reviews: null, test: null }),
    true,
  )
  const linked = view.lines.filter((line) => lineDocsUrl(line) !== null)
  assert.deepEqual(linked, view.lines.slice(0, 2))
  const url = lineDocsUrl(linked[0])!
  assert.equal(url, `${DOCS_URL}workflows/update-copies/`)
  const page = `../../../website/src/content/docs/${url.slice(DOCS_URL.length, -1)}.mdx`
  assert.ok(existsSync(new URL(page, import.meta.url)))
})

test('a Run that has merged says that it was ready, not that it is', () => {
  const found = readiness({ ready: true })
  assert.deepEqual(readinessView(found, false, true).head, {
    text: 'Was ready to merge',
    tone: 'ready',
  })
  assert.equal(readinessView(found, false).head.text, 'Ready to merge')
})
