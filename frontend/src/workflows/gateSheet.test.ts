import assert from 'node:assert/strict'
import { test } from 'node:test'
import { gateDock } from './gateDock.ts'
import { gateSheet, resolutionsAfterGate, resolutionsView } from './gateSheet.ts'

const gate = (extra: object = {}) => ({
  state: 'at_gate',
  gate: {
    step_key: 'ask',
    message: 'Post it?',
    answers: ['go', 'no'],
    effects: [
      { answer: 'go', effect: 'Posts the brief.' },
      { answer: 'no', effect: null },
    ],
    track: 'small',
    workflow_name: 'Implement',
    workflow_gate_count: 2,
    ...extra,
  },
})

const sheetOf = (extra: object = {}) => gateSheet(gateDock(gate(extra))!)

test('the sheet orders what the Run wants, what each Answer will do, the evidence, then the Answers', () => {
  const sheet = sheetOf()
  assert.deepEqual(Object.keys(sheet), ['wants', 'wantsIsMessage', 'conflicts', 'suggestion', 'effects', 'evidence', 'answers'])
  assert.equal(sheet.wants, 'Post it?')
  assert.deepEqual(sheet.answers, ['go', 'no'])
})

test('an Answer with nothing said of what it does is left out of what the Answers will do', () => {
  assert.deepEqual(sheetOf().effects, [{ answer: 'go', effect: 'Posts the brief.' }])
  assert.deepEqual(sheetOf({ effects: [] }).effects, [])
})

test('the evidence names the Track, the Workflow and its Gates, and is folded by default', () => {
  const [about] = sheetOf().evidence
  assert.equal(about.title, 'The Run')
  assert.deepEqual(about.lines, ['Track: small', 'Workflow: Implement, 2 Gates'])
  assert.equal(about.open, false)
})

test('only the fold about the Run links to the Track picks', () => {
  const sheet = sheetOf({ track_change: { from_track: 'trivial', to_track: 'large', reason: 'Big.', workflow_name: 'large' } })
  assert.deepEqual(
    sheet.evidence.map((fold) => [fold.title, fold.trackPicks === true]),
    [
      ['The Run', true],
      ['The Assessment', false],
      ['The rule that matched', false],
      ['Reason, from the Agent', false],
      ['Workflow that would run', false],
    ],
  )
})

test('a Workflow with one Gate and a Task with no Track say so', () => {
  const [about] = sheetOf({ track: null, workflow_gate_count: 1 }).evidence
  assert.deepEqual(about.lines, ['Track: untriaged', 'Workflow: Implement, 1 Gate'])
})

test('the evidence holds the list a Delegate step will write, with its Workflow', () => {
  const sheet = sheetOf({
    delegations: [
      {
        workflow_name: 'Implement',
        items: [{ title: 'One', body: 'First.' }],
        problem: null,
      },
    ],
  })
  const list = sheet.evidence.find((section) => section.title === 'Child Tasks to create')
  assert.deepEqual(list?.lines, ['One'])
  assert.deepEqual(list?.items, [{ title: 'One', body: 'First.' }])
  assert.equal(list?.open, false)
})

test('at the Track change Gate what the Run wants is the change, and the reason is evidence', () => {
  const sheet = sheetOf({
    step_key: 'cdeck:track',
    message: 'Move the Task? Reason given: Big.',
    track_change: {
      from_track: 'trivial',
      to_track: 'large',
      reason: 'Big.',
      workflow_name: 'Breakdown',
      assessment_before: { kind: 'technical', effort: 'trivial', areas: [] },
      assessment_after: { kind: 'technical', effort: 'large', areas: ['auth'] },
      to_place: 1,
    },
  })
  assert.equal(sheet.wants, 'Change the Track: trivial → large?')
  const assessment = sheet.evidence.find((section) => section.title === 'The Assessment')
  assert.deepEqual(assessment?.lines, [
    'Before: technical · trivial',
    'After: technical · large · auth',
  ])
  assert.equal(assessment?.open, true)
  const rule = sheet.evidence.find((section) => section.title === 'The rule that matched')
  assert.deepEqual(rule?.lines, ['rule 2, large'])
  const reason = sheet.evidence.find((section) => section.title === 'Reason, from the Agent')
  assert.deepEqual(reason?.lines, ['Big.'])
  const next = sheet.evidence.find((section) => section.title === 'Workflow that would run')
  assert.deepEqual(next?.lines, ['Breakdown'])
})

test('a Gate from an older server, with no effects or facts, still has a sheet', () => {
  const sheet = gateSheet(
    gateDock({ state: 'at_gate', gate: { step_key: 'a', message: 'M', answers: ['go'] } })!,
  )
  assert.deepEqual(sheet.effects, [])
  assert.deepEqual(sheet.evidence, [])
})

type Step = NonNullable<Parameters<typeof resolutionsView>[0]>
type Found = NonNullable<Step['resolutions']>
type Difference = Found['resolutions'][number]['other_files'][number]

const child = (id: number, title: string, issue: number | null = null) => ({
  task_id: id, task_number: id,
  run_id: id + 100,
  issue_number: issue,
  title,
})

const difference = (extra: Partial<Difference> = {}): Difference => ({
  path: 'a.txt',
  change: 'changed',
  binary: false,
  text: '@@ -1,2 +1 @@\n same\n-dropped\n-- gone\n+kept',
  lines_left_out: 0,
  ...extra,
})

const resolution = (extra: Partial<Found['resolutions'][number]> = {}) => ({
  merge_commit: 'abcdef1234567890',
  onto: { branch: 'cdeck/1-parent', children: [child(2, 'First')] },
  merged: { branch: 'cdeck/3-second', children: [child(3, 'Second'), child(4, 'Third', 12)] },
  files: [
    {
      path: 'a.txt',
      reason: 'kept both',
      against_onto: difference({ change: 'same', text: '' }),
      against_merged: difference(),
    },
  ],
  other_files: [],
  ...extra,
})

const found = (extra: Partial<Found> = {}): Found => ({
  resolutions: [resolution()],
  left_at: '1111111122222222',
  tip: '1111111122222222',
  moved: false,
  ...extra,
})

const viewOf = (extra: Partial<Found> = {}, state = 'waiting') =>
  resolutionsView({ state, resolutions: found(extra) })!

/** How the view words a difference from the branch that was merged. */
const merged = (extra: Partial<Difference>) =>
  viewOf({
    resolutions: [
      resolution({
        files: [
          { path: 'a.txt', reason: '', against_onto: difference(), against_merged: difference(extra) },
        ],
      }),
    ],
  }).resolutions[0].files[0].differences[0]

test('each Conflict shows both branches with their Child Tasks', () => {
  const [shown] = viewOf().resolutions
  assert.equal(shown.heading, 'Commit abcdef12')
  assert.deepEqual(shown.sides, [
    { label: 'Merged', branch: 'cdeck/3-second', children: ['T-3 Second', '#12 Third'] },
    { label: 'onto', branch: 'cdeck/1-parent', children: ['T-2 First'] },
  ])
})

test('a file in Conflict shows the reason and how it differs from either side', () => {
  const [file] = viewOf().resolutions[0].files
  assert.equal(file.path, 'a.txt')
  assert.equal(file.reason, 'kept both')
  const [fromMerged, fromOnto] = file.differences
  assert.equal(fromMerged.heading, 'Compared with cdeck/3-second: +1 −2')
  assert.deepEqual(
    fromMerged.lines.map((line) => line.kind),
    ['hunk', 'context', 'removed', 'removed', 'added'],
  )
  assert.deepEqual([fromMerged.note, fromMerged.cut], [null, null])
  // Taken whole from that side.
  assert.equal(fromOnto.heading, 'Compared with cdeck/1-parent')
  assert.equal(fromOnto.note, 'The same as on cdeck/1-parent.')
  assert.deepEqual(fromOnto.lines, [])
})

test('a very long difference says how much of it was left out, and counts no lines', () => {
  const cut = merged({ lines_left_out: 312 })
  assert.equal(cut.cut, 'Too long to show whole: 312 lines left out here.')
  assert.equal(cut.heading, 'Compared with cdeck/3-second')
  assert.equal(merged({ lines_left_out: 1 }).cut, 'Too long to show whole: 1 line left out here.')
})

test('a deleted, added, binary or missing file is said in words', () => {
  assert.equal(merged({ change: 'deleted' }).note, 'The Agent’s result doesn’t have this file.')
  assert.equal(merged({ change: 'added' }).note, 'cdeck/3-second doesn’t have this file.')
  const binary = merged({ binary: true, text: '' })
  assert.equal(binary.note, 'It is a binary file, so there are no lines to show.')
  assert.deepEqual(binary.lines, [])
  assert.equal(
    merged({ change: 'deleted', binary: true, text: '' }).note,
    'The Agent’s result doesn’t have this file. It is a binary file, so there are no lines to show.',
  )
  assert.equal(
    merged({ change: 'absent', text: '' }).note,
    'Neither cdeck/3-second nor the Agent’s result has this file.',
  )
})

test('the other files the Agent changed are listed apart', () => {
  const other = difference({ path: 'glue.txt', change: 'added', text: '@@ -0,0 +1 @@\n+x' })
  const [shown] = viewOf({ resolutions: [resolution({ other_files: [other] })] }).resolutions
  assert.deepEqual(shown.files.map((file) => file.path), ['a.txt'])
  assert.deepEqual(shown.otherFiles.map((file) => file.path), ['glue.txt'])
  assert.equal(shown.otherFiles[0].difference.heading, 'What the Agent changed: +1 −0')
  assert.equal(shown.otherFiles[0].difference.note, 'The Agent added this file.')
})

test('the Gate asks about every Conflict at once and says how to correct one', () => {
  assert.match(viewOf().wants, /^Keep how an Agent resolved 1 Conflict on cdeck\/1-parent\?/)
  const two = viewOf({ resolutions: [resolution(), resolution({ merge_commit: 'f'.repeat(40) })] })
  assert.match(two.wants, /resolved 2 Conflicts on/)
  assert.match(two.wants, /open a Session on this Task, commit there, end the Session/)
  assert.equal(two.resolutions.length, 2)
})

test('it says when the branch has moved since cdeck left it, as go then takes it as it is', () => {
  assert.equal(viewOf().moved, null)
  const moved = viewOf({ moved: true, tip: '3333333344444444' }).moved!
  assert.match(moved, /has moved since cdeck left it at 11111111: it is at 33333333 now/)
  assert.match(moved, /go takes the branch as it is/)
  assert.match(viewOf({ moved: true, tip: null }).moved!, /is gone, so go will be refused/)
  assert.match(viewOf({ moved: null, tip: null }).moved!, /can’t tell/)
})

test('once the Gate is over it says so of the past, and nothing of what was never told', () => {
  const after = viewOf({ moved: true, tip: '3333333344444444' }, 'succeeded').moved!
  assert.match(after, /had moved when this Gate ended: cdeck left it at 11111111, and it was at 3/)
  assert.equal(viewOf({ moved: null, tip: null }, 'cancelled').moved, null)
})

test('the Gate dock gives the sheet the Conflicts, and the timeline keeps them once it is over', () => {
  const waiting = { key: 'cdeck:combine:c:2', state: 'waiting', resolutions: found() }
  const earlier = { key: 'cdeck:combine:c', state: 'succeeded', resolutions: found({ left_at: 'e' }) }
  const plain = { key: 'c', state: 'waiting', resolutions: null }
  const dock = gateDock({
    state: 'at_gate',
    gate: { step_key: waiting.key, message: 'M', answers: ['go', 'no'], resolutions: found() },
  })!
  const sheet = gateSheet(dock)
  assert.deepEqual(sheet.conflicts, resolutionsView(waiting))
  assert.equal(sheet.wants, sheet.conflicts!.wants)
  assert.equal(gateSheet(gateDock({ state: 'at_gate', gate: { step_key: 'c', message: 'M', answers: ['go'] } })!).conflicts, null)
  // After a Retry the earlier Gate stays readable, and the one waiting is on the sheet.
  assert.deepEqual([plain, earlier, waiting].map((step) => resolutionsAfterGate(step) !== null), [false, true, false])
})

/** The lines that say how each Resolution of a Merge step was tested. */
const testedLines = (state: string, resolved: unknown, type = 'merge') =>
  resolutionsView({ type, state, output: { resolved }, resolutions: found() })!.resolutions.map(
    (shown) => shown.tested,
  )

test('a Merge step says how each Resolution was tested', () => {
  const entry = (tested: string | null) => [{ merge_commit: 'abcdef1234567890', tested }]
  assert.deepEqual(testedLines('succeeded', entry('verify')), [
    'Tested: the Verify commands passed on it.',
  ])
  assert.deepEqual(testedLines('succeeded', entry('checks')), [
    'Tested: a GitHub check passed on it.',
  ])
  for (const state of ['skipped', 'failed', 'cancelled', 'succeeded']) {
    assert.deepEqual(testedLines(state, entry(null)), [
      'Not tested: neither the Verify commands nor a GitHub check passed on it.',
    ])
  }
  assert.deepEqual(testedLines('running', entry(null)), ['Not tested yet.'])
})

test('nothing is said of testing where the step lists no such Resolution, or is no Merge step', () => {
  // As after a Retry, which clears the result but keeps the Attempts.
  assert.deepEqual(testedLines('running', []), [null])
  assert.deepEqual(testedLines('running', undefined), [null])
  assert.deepEqual(testedLines('succeeded', [{ merge_commit: 'abcdef1234567890' }], 'combine'), [null])
})

test('so does the step that resolves a Conflict when you ask', () => {
  const resolved = [{ merge_commit: 'abcdef1234567890', tested: 'verify' }]
  assert.deepEqual(testedLines('succeeded', resolved, 'resolve'), [
    'Tested: the Verify commands passed on it.',
  ])
})

test('a Task merged into the default branch with no Run is named all the same', () => {
  const merged = { branch: 'main', children: [{ ...child(7, 'By hand'), run_id: null }] }
  const [shown] = viewOf({ resolutions: [resolution({ merged })] }).resolutions
  assert.deepEqual(shown.sides[0].children, ['T-7 By hand'])
})

test('only the Gate\u2019s own message is rendered as markdown', () => {
  assert.equal(sheetOf().wantsIsMessage, true)
  const moved = gateDock(
    gate({
      track_change: {
        change: 'small to large',
        rule: 'r',
        reason: 'Big.',
        workflow: 'Breakdown',
        before: 'a',
        after: 'b',
      },
    }),
  )!
  assert.equal(gateSheet(moved).wantsIsMessage, false)
})
