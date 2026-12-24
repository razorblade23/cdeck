import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  assessmentChangeLines,
  pickerChoices,
  runTrackParts,
  runSheetWhy,
  trackHandover,
  trackRunButton,
} from './trackRun.ts'
import type { TrackPickRead } from './api.ts'
import type { RunState } from './runStates.ts'

const open = { column: 'next', has_unfinished_run: false } as const
const entry = (over: Partial<TrackPickRead> = {}): TrackPickRead => ({
  task_id: 1, task_number: 1,
  workflow_id: 'small',
  workflow_name: 'Small change',
  refusal_reason: null,
  ...over,
})

test('Run resolves to the Workflow picked for the Track', () => {
  assert.deepEqual(trackRunButton(open, entry()), {
    offered: true,
    workflowId: 'small',
    refusalReason: null,
  })
})

test('Run is not offered in Done or while the Task has an unfinished Run', () => {
  assert.equal(trackRunButton({ column: 'done', has_unfinished_run: false }, entry()).offered, false)
  assert.equal(trackRunButton({ column: 'now', has_unfinished_run: true }, entry()).offered, false)
})

test('Run is offered but disabled with the reason when the Track is blocked', () => {
  const found = trackRunButton(
    open,
    entry({ workflow_id: null, workflow_name: null, refusal_reason: 'The small Track has no pick.' }),
  )

  assert.deepEqual(found, {
    offered: true,
    workflowId: null,
    refusalReason: 'The small Track has no pick.',
  })
})

test('Run waits, disabled, until the resolution has been read', () => {
  const found = trackRunButton(open, undefined)

  assert.equal(found.offered, true)
  assert.equal(found.workflowId, null)
})

test('the sheet says which Track a Run is under and why', () => {
  assert.equal(
    runSheetWhy({ track: 'small', assessment_source: 'triage', assessment_reason: 'one file' }),
    'small, set by triage: one file',
  )
  assert.equal(
    runSheetWhy({ track: 'large', assessment_source: 'you', assessment_reason: null }),
    'large, set by you',
  )
  assert.equal(
    runSheetWhy({ track: null, assessment_source: null, assessment_reason: null }),
    'untriaged, so Triage runs first',
  )
})

const none = { track_place: null, assessment: null }
const small = { kind: 'technical', effort: 'small', areas: [] }

test('the Run header shows the Track, its rule, the Assessment and why: Triage, Escalate or you', () => {
  assert.deepEqual(
    runTrackParts({
      track: 'small',
      track_place: 2,
      assessment: { kind: 'technical', effort: 'small', areas: ['ui', 'auth'] },
      assessment_source: 'triage',
      assessment_reason: 'one file',
    }),
    {
      track: 'small',
      rule: 'rule 3',
      assessment: 'technical · small · ui, auth',
      why: 'Triage: one file',
    },
  )
  assert.equal(
    runTrackParts({ ...none, track: 'small', assessment_source: 'escalation', assessment_reason: 'bigger' }).why,
    'Escalate: bigger',
  )
  assert.equal(
    runTrackParts({ ...none, track: 'large', assessment_source: 'you', assessment_reason: null }).why,
    'You changed the Assessment',
  )
  assert.equal(
    runTrackParts({ ...none, track: 'large', assessment_source: 'you', assessment_reason: 'my call' }).why,
    'You changed the Assessment: my call',
  )
})

test('a Run with a Track and no recorded source says nothing of why, and an untriaged one says so', () => {
  assert.deepEqual(
    runTrackParts({ ...none, track: 'small', assessment_source: null, assessment_reason: null }),
    { track: 'small', rule: null, assessment: null, why: null },
  )
  assert.deepEqual(
    runTrackParts({ ...none, track: null, assessment_source: null, assessment_reason: null }),
    { track: 'untriaged', rule: null, assessment: null, why: null },
  )
})

test('an Escalate that kept the Track is listed with the Assessment before and after', () => {
  const lines = assessmentChangeLines({
    assessment_changes: [
      {
        before: small,
        after: { kind: 'technical', effort: 'small', areas: ['ui'] },
        reason: 'It touches the UI',
        source: 'escalation',
        track: 'small',
        place: 2,
      },
    ],
  })

  assert.deepEqual(lines, [
    'Escalate: technical · small → technical · small · ui. Track small kept (rule 3, small): It touches the UI',
  ])
})

test('a Run with no kept Escalates lists none', () => {
  assert.deepEqual(assessmentChangeLines({}), [])
  assert.deepEqual(assessmentChangeLines({ assessment_changes: [] }), [])
})

test('a picker lists only the Workflows that name the Project and are valid', () => {
  const all = [
    { id: 'a', name: 'A', projects: ['mine'], usable: true },
    { id: 'b', name: 'B', projects: ['other'], usable: true },
    { id: 'c', name: 'C', projects: ['mine', 'other'], usable: true },
    { id: 'd', name: 'D', projects: ['mine'], usable: false },
    { id: 'e', name: 'E', projects: null, usable: false },
  ]

  assert.deepEqual(
    pickerChoices(all, 'mine', null).map((w) => w.id),
    ['a', 'c'],
  )
})

test('a pick that no longer qualifies stays listed so that the picker shows it', () => {
  const all = [{ id: 'a', name: 'A', projects: ['other'], usable: true }]

  assert.deepEqual(
    pickerChoices(all, 'mine', 'gone').map((w) => w.id),
    ['gone'],
  )
})

const linked = (run_id: number, workflow_name: string, state: RunState = 'running') => ({
  run_id,
  task_title: 'Fix it',
  workflow_name,
  state,
})

test('a Run that ended at a Track change shows from to, the reason and the follow-on Run', () => {
  const handover = trackHandover({
    track: null,
    track_to: 'small',
    track_to_reason: 'One file.',
    track_note: null,
    follow_on: linked(9, 'Small change', 'at_gate'),
    carried_from: null,
  })

  assert.equal(handover.change, 'untriaged → small: One file.')
  assert.deepEqual(handover.followOn, { runId: 9, text: 'Followed by Small change · At a Gate' })
  assert.equal(handover.carriedFrom, null)
  assert.equal(handover.note, null)
})

test('a follow-on Run links back to the Run whose Approval it carries over', () => {
  const handover = trackHandover({
    track: 'small',
    track_to: null,
    track_to_reason: null,
    track_note: null,
    follow_on: null,
    carried_from: linked(4, 'Triage', 'completed'),
  })

  assert.equal(handover.change, null)
  assert.deepEqual(handover.carriedFrom, {
    runId: 4,
    text: 'Approval carried over from Triage',
  })
})

test('a follow-on Run begun by your go at the Track Gate says so, not that it was carried over', () => {
  const handover = trackHandover({
    track: 'large',
    track_to: null,
    track_to_reason: null,
    track_note: null,
    follow_on: null,
    carried_from: linked(4, 'Triage', 'completed'),
    approval: { answer: 'go' },
  })

  assert.deepEqual(handover.carriedFrom, {
    runId: 4,
    text: 'Approved by your go at the Gate of Triage',
  })
})

test('a refused change shows its note and a change without a reason shows just from to', () => {
  const handover = trackHandover({
    track: 'trivial',
    track_to: 'large',
    track_to_reason: '',
    track_note: 'The Track is unchanged.',
    follow_on: null,
    carried_from: null,
  })

  assert.equal(handover.change, 'trivial → large')
  assert.equal(handover.note, 'The Track is unchanged.')
})
