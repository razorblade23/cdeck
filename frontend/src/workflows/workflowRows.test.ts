import assert from 'node:assert/strict'
import { test } from 'node:test'
import { workflowRow } from './workflowRows.ts'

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
  ...more,
})

test('a usable file with no Trigger shows no Trigger and no problem', () => {
  const row = workflowRow(entry())
  assert.equal(row.usable, true)
  assert.equal(row.statusLabel, 'Usable')
  assert.equal(row.problem, null)
  assert.equal(row.trigger, null)
  assert.equal(row.projects, 'mine, other')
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
  assert.equal(row.projects, 'Unknown')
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
