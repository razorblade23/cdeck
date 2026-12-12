import assert from 'node:assert/strict'
import { test } from 'node:test'
import { offeredSkills, switchedOn } from './starterSkills.ts'

const saved = [
  { agent: 'claude-code', project_id: null, name: 'review' },
  { agent: 'codex', project_id: null, name: 'tdd' },
  { agent: 'codex', project_id: 3, name: 'tdd' },
  { agent: 'codex', project_id: 3, name: 'plan' },
  { agent: 'codex', project_id: 4, name: 'other' },
]

test('a Start offers only the Starter skills of its own Agent, each name once', () => {
  assert.deepEqual(offeredSkills(saved, 'codex', 3), ['tdd', 'plan'])
  assert.deepEqual(offeredSkills(saved, 'claude-code', 3), ['review'])
  assert.deepEqual(offeredSkills(saved, 'nobody', 3), [])
})

test('a section shows the skills switched on for its Agent and Project alone', () => {
  assert.deepEqual([...switchedOn(saved, 'codex', null)], ['tdd'])
  assert.deepEqual([...switchedOn(saved, 'codex', 3)], ['tdd', 'plan'])
  assert.deepEqual([...switchedOn(saved, 'claude-code', 3)], [])
})
