import assert from 'node:assert/strict'
import { test } from 'node:test'
import { findingsSection, type Finding } from './findings.ts'

// A Project of Go sources, with no tests of its own.
function finding(number: number, more: Partial<Finding> = {}): Finding {
  return {
    number,
    title: 'Total is wrong',
    grade: 'blocking',
    basis: 'spec',
    where: 'internal/ledger/sum.go:7',
    problem: 'It adds twice.',
    trigger: '',
    path: '',
    outcome: '',
    older: false,
    state: 'open',
    reason: '',
    covered_by: '',
    not_fixed: false,
    overruled: false,
    ...more,
  }
}

const list = (step_key: string, findings: Finding[], pass_number: number | null = null) => ({
  step_key,
  step_id: step_key.length,
  pass_number,
  findings,
})

test('a Run without a findings step has no section', () => {
  assert.equal(findingsSection(null), null)
  assert.equal(findingsSection(undefined), null)
})

test('a section before any list, and a step whose list is empty, say so', () => {
  assert.deepEqual(findingsSection([]), { open: 0, empty: 'No findings yet.', steps: [] })

  const [step] = findingsSection([list('review', [])])!.steps

  assert.equal(step.empty, 'No findings.')
  assert.equal(step.settledLabel, null)
})

test('under a step: open ones first, then deferred, then the rejected and fixed ones apart', () => {
  const found = [
    finding(1, { state: 'fixed' }),
    finding(2, { state: 'deferred', reason: 'Later' }),
    finding(3, { state: 'rejected', reason: 'Only listed: taste' }),
    finding(4),
    finding(5, { state: 'fixed' }),
    finding(6, { grade: 'tidy_up' }),
  ]

  const [step] = findingsSection([list('review', found)])!.steps

  assert.deepEqual(
    step.open.map((row) => row.number),
    [4, 6],
  )
  assert.deepEqual(
    step.deferred.map((row) => row.number),
    [2],
  )
  assert.deepEqual(
    step.settled.map((row) => row.number),
    [3, 1, 5],
  )
  assert.equal(step.settledLabel, '1 rejected, 2 fixed')
  assert.equal(step.empty, null)
})

test('a finding tells its grade, state, place and problem in words', () => {
  const [step] = findingsSection([
    list('review', [finding(1), finding(2, { grade: 'other', where: '' })]),
  ])!.steps

  assert.deepEqual(step.open[0], {
    number: 1,
    title: 'Total is wrong',
    facts: ['Blocking', 'Open', 'internal/ledger/sum.go:7'],
    problem: 'It adds twice.',
    reason: null,
    task: null,
  })
  assert.deepEqual(step.open[1].facts, ['Open'])
})

test('a rejected or deferred finding shows its reason, and no other does', () => {
  const [step] = findingsSection([
    list('review', [
      finding(1, { reason: 'Seen again' }),
      finding(2, { state: 'deferred', reason: 'Older than this Task' }),
      finding(3, { state: 'rejected', reason: 'It is meant so' }),
      finding(4, { state: 'fixed', reason: 'Done in the last fix' }),
    ]),
  ])!.steps

  assert.equal(step.open[0].reason, null)
  assert.equal(step.deferred[0].reason, 'Older than this Task')
  assert.deepEqual(
    step.settled.map((row) => row.reason),
    ['It is meant so', null],
  )
})

test('lists of two steps stay apart, each under its name with its Pass', () => {
  const section = findingsSection([
    list('review', [finding(1)], 2),
    list('pages', [finding(1)]),
  ])!

  assert.deepEqual(
    section.steps.map((step) => [step.key, step.pass, step.open.length]),
    [
      ['review', 'Pass 2', 1],
      ['pages', null, 1],
    ],
  )
  assert.equal(section.open, 2)
})

test('a deferred finding names the Task made of it, or the one that covers it', () => {
  const [step] = findingsSection([
    list('review', [
      finding(1, { state: 'deferred', task: { id: 40, number: 7, covers: false } }),
      finding(2, { state: 'deferred', task: { id: 41, number: 3, covers: true } }),
      finding(3, { state: 'deferred' }),
    ]),
  ])!.steps

  assert.deepEqual(
    step.deferred.map((row) => row.task),
    [{ words: 'Task', name: 'T-7', taskId: 40 }, { words: 'Covered by', name: 'T-3', taskId: 41 }, null],
  )
})

test('an open tidy-up that the fixer left reads as not fixed, and still counts as open', () => {
  const section = findingsSection([
    list('review', [finding(1, { grade: 'tidy_up', not_fixed: true })]),
  ])!

  assert.deepEqual(section.steps[0].open[0].facts, [
    'Tidy-up',
    'Not fixed',
    'internal/ledger/sum.go:7',
  ])
  assert.equal(section.open, 1)
})

test('what you overruled at a Gate says so', () => {
  const section = findingsSection([
    list('review', [finding(1, { state: 'deferred', reason: 'Later.', overruled: true })]),
  ])!

  assert.deepEqual(section.steps[0].deferred[0].facts.slice(0, 3), [
    'Blocking',
    'Deferred',
    'Overruled by you',
  ])
})
