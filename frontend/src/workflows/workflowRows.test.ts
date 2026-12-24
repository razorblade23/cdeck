import assert from 'node:assert/strict'
import { test } from 'node:test'
import { discardQuestion, workflowRow, workflowRows } from './workflowRows.ts'

const entry = (more: Record<string, unknown> = {}) => ({
  id: 'triage',
  file_name: 'triage.yml',
  name: 'Triage',
  description: 'Looks at an Issue.',
  projects: ['mine', 'other'],
  usable: true,
  unusable_reason: null,
  trigger_label: null,
  trigger_state: null,
  warnings: [],
  ...more,
})

test('a usable file with no Trigger shows no Trigger and no problem', () => {
  const row = workflowRow(entry())
  assert.equal(row.usable, true)
  assert.equal(row.statusLabel, 'Usable')
  assert.equal(row.problem, null)
  assert.equal(row.trigger, null)
  assert.deepEqual(row.projects, ['mine', 'other'])
})

test('a row carries the warnings, and stays usable', () => {
  const warnings = ["Step 'work' runs a Verify command in 'backend', which mine doesn't have."]
  const row = workflowRow(entry({ warnings }))
  assert.deepEqual(row.warnings, warnings)
  assert.equal(row.usable, true)
  assert.equal(row.statusLabel, 'Usable')
  assert.equal(row.problem, null)
})

test('a Draft with no file has no warnings', () => {
  const [row] = workflowRows(
    [],
    [{ file_id: 'new', reason: 'x', task_id: null, is_new: true, created_at: '', text: '' } as never],
  )
  assert.deepEqual(row.warnings, [])
})

test('a Draft with no file names the Projects its text does, or none that can be told', () => {
  const projects = (text: string) =>
    workflowRows(
      [],
      [{ file_id: 'new', reason: 'x', task_id: null, is_new: true, created_at: '', text } as never],
    )[0].projects
  assert.deepEqual(projects('projects: [mine, other]\n'), ['mine', 'other'])
  assert.equal(projects('projects: [mine'), null)
  assert.equal(projects('projects: mine'), null)
})

test('a row carries the file name, extension and all, beside the name', () => {
  const row = workflowRow(entry())
  assert.equal(row.name, 'Triage')
  assert.equal(row.fileName, 'triage.yml')
  assert.equal(workflowRow(entry({ usable: false, name: 'triage' })).fileName, 'triage.yml')
})

test('an invalid file is not usable and carries its error', () => {
  const row = workflowRow(
    entry({ usable: false, unusable_reason: 'Bad.', projects: null, description: null }),
  )
  assert.equal(row.usable, false)
  assert.equal(row.statusLabel, 'Not usable')
  assert.equal(row.problem, 'Bad.')
  assert.equal(row.projects, null)
  assert.equal(row.description, null)
})

test('a Trigger shows its label and its state', () => {
  for (const [state, label] of [
    ['live', 'Live'],
    ['disabled', 'Disabled'],
    ['clashing', 'Clashing'],
  ]) {
    const { trigger } = workflowRow(entry({ trigger_label: 'go', trigger_state: state }))
    assert.deepEqual(trigger, { label: 'go', state, stateLabel: label })
  }
})

test('a clashing Trigger says that neither file fires', () => {
  const { trigger, triggerNote } = workflowRow(
    entry({ trigger_label: 'go', trigger_state: 'clashing' }),
  )
  assert.equal(trigger?.state, 'clashing')
  assert.match(triggerNote ?? '', /neither/i)
})

const draft = (more: Record<string, unknown> = {}) => ({
  file_id: 'triage',
  is_new: false,
  text: 'name: x',
  version: 'v1',
  task_id: 301,
  task_number: 7,
  reason: 'Add a check.',
  created_at: '2026-12-20T10:00:00Z',
  ...more,
})

test('a file with a Draft is marked on its own row and still offers Edit', () => {
  const [row, ...rest] = workflowRows([entry()], [draft()])
  assert.equal(rest.length, 0)
  assert.equal(row.id, 'triage')
  assert.equal(row.name, 'Triage')
  assert.deepEqual(row.draft, {
    reason: 'Add a check.',
    taskNumber: 7,
    isNew: false,
    createdAt: '2026-12-20T10:00:00Z',
  })
  assert.equal(row.draftOnly, false)
  assert.equal(row.canEdit, true)
})

test('a file without a Draft is not marked', () => {
  const [row] = workflowRows([entry()], [draft({ file_id: 'other' })])
  assert.equal(row.draft, null)
})

test('a Draft for a new file is a row of its own, marked as a Draft', () => {
  const rows = workflowRows([entry()], [draft({ file_id: 'fresh', is_new: true, version: null })])
  assert.deepEqual(
    rows.map((r) => r.id),
    ['triage', 'fresh'],
  )
  const row = rows[1]
  assert.equal(row.draftOnly, true)
  assert.equal(row.name, 'fresh')
  assert.equal(row.draft?.isNew, true)
  assert.equal(row.statusLabel, 'Draft')
  assert.equal(row.usable, false)
  assert.equal(row.problem, null)
})

test('a Draft row has no Trigger, no Edit and nothing to Dispatch', () => {
  const [row] = workflowRows([], [draft({ file_id: 'fresh', is_new: true })])
  assert.equal(row.trigger, null)
  assert.equal(row.canEdit, false)
  assert.equal(row.canDispatch, false)
})

test('a file row never offers Dispatch either', () => {
  assert.equal(workflowRows([entry()], [draft()])[0].canDispatch, false)
  assert.equal(workflowRows([entry()], [])[0].canDispatch, false)
})

test('a new-file Draft whose id has since a file shows on that file row', () => {
  const rows = workflowRows([entry()], [draft({ is_new: true })])
  assert.equal(rows.length, 1)
  assert.equal(rows[0].draftOnly, false)
  assert.equal(rows[0].draft?.isNew, true)
})

test('Open draft is offered on a file that has a Draft and on a Draft for a file that is not there', () => {
  const rows = workflowRows([entry()], [draft(), draft({ file_id: 'fresh', is_new: true })])
  assert.equal(rows[0].canOpenDraft, true)
  assert.equal(rows[1].canOpenDraft, true)
  assert.equal(workflowRows([entry()], [])[0].canOpenDraft, false)
})

test('Discard is offered on every row with a Draft, including a Draft for a file that is not there', () => {
  const rows = workflowRows(
    [entry(), entry({ id: 'plain' })],
    [draft(), draft({ file_id: 'fresh', is_new: true })],
  )
  assert.deepEqual(
    rows.map((r) => r.canDiscard),
    [true, false, true],
  )
})

test('asking before Discard names the file, says what is lost and that the file stays', () => {
  const [changed] = workflowRows([entry()], [draft()])
  const text = discardQuestion(changed)
  assert.match(text, new RegExp(changed.fileName))
  assert.match(text, /cannot be brought back/)
  assert.match(text, /stays as it is on disk/)
  const [fresh] = workflowRows([], [draft({ file_id: 'fresh', is_new: true })])
  assert.match(discardQuestion(fresh), /No file is created/)
})
