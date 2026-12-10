import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  pickerChoices,
  runHeaderTrack,
  runSheetWhy,
  trackRunButton,
  type TrackRunEntry,
} from './trackRun.ts'

const open = { column: 'next', has_unfinished_run: false } as const
const entry = (over: Partial<TrackRunEntry> = {}): TrackRunEntry => ({
  task_id: 1,
  workflow_id: 'small',
  workflow_name: 'Small change',
  blocked_reason: null,
  ...over,
})

test('Run resolves to the Workflow picked for the Track', () => {
  assert.deepEqual(trackRunButton(open, entry()), {
    offered: true,
    workflowId: 'small',
    blockedReason: null,
  })
})

test('Run is not offered in Done or while the Task has an unfinished Run', () => {
  assert.equal(trackRunButton({ column: 'done', has_unfinished_run: false }, entry()).offered, false)
  assert.equal(trackRunButton({ column: 'now', has_unfinished_run: true }, entry()).offered, false)
})

test('Run is offered but disabled with the reason when the Track is blocked', () => {
  const found = trackRunButton(
    open,
    entry({ workflow_id: null, workflow_name: null, blocked_reason: 'The small Track has no pick.' }),
  )

  assert.deepEqual(found, {
    offered: true,
    workflowId: null,
    blockedReason: 'The small Track has no pick.',
  })
})

test('Run waits, disabled, until the resolution has been read', () => {
  const found = trackRunButton(open, undefined)

  assert.equal(found.offered, true)
  assert.equal(found.workflowId, null)
})

test('the sheet says which Track a Run is under and why', () => {
  assert.equal(
    runSheetWhy({ track: 'small', track_source: 'run', track_reason: 'one file' }),
    'small, set by triage: one file',
  )
  assert.equal(
    runSheetWhy({ track: 'large', track_source: 'user', track_reason: null }),
    'large, set by you',
  )
  assert.equal(
    runSheetWhy({ track: null, track_source: null, track_reason: null }),
    'untriaged, so Triage runs first',
  )
})

test('the Run header shows the Track and why: triage reason, override, or untriaged', () => {
  assert.equal(
    runHeaderTrack({ track: 'small', track_source: 'triage', track_reason: 'one file' }),
    'small · triage: one file',
  )
  assert.equal(
    runHeaderTrack({ track: 'small', track_source: 'escalation', track_reason: 'bigger' }),
    'small · escalation: bigger',
  )
  assert.equal(
    runHeaderTrack({ track: 'large', track_source: 'override', track_reason: null }),
    'large · override',
  )
  assert.equal(
    runHeaderTrack({ track: 'large', track_source: 'override', track_reason: 'my call' }),
    'large · override: my call',
  )
  assert.equal(
    runHeaderTrack({ track: null, track_source: null, track_reason: null }),
    'untriaged',
  )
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
