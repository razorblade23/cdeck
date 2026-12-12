import assert from 'node:assert/strict'
import { test } from 'node:test'
import { sessionRequest, withStarterSkill, withStop, withSwap } from './sessionRequest.ts'

const task = { id: 7, project_id: 3 }

test('a Start with a chosen model sends it', () => {
  assert.deepEqual(sessionRequest(task, false, 'haiku'), {
    taskId: 7,
    projectId: 3,
    resume: false,
    stop_session_task_ids: [],
    model: 'haiku',
  })
})

test('a Start with Default sends no model', () => {
  assert.equal('model' in sessionRequest(task, false, null), false)
  assert.equal('model' in sessionRequest(task, false), false)
})

test('a Resume sends no model, whatever was chosen', () => {
  assert.equal('model' in sessionRequest(task, true, 'haiku'), false)
})

test('a Start with a chosen Agent sends its key, and a Resume or the default sends none', () => {
  assert.equal(sessionRequest(task, false, null, 'codex').agent, 'codex')
  assert.equal('agent' in sessionRequest(task, false, null, null), false)
  assert.equal('agent' in sessionRequest(task, true, null, 'codex'), false)
})

test('the Starter skill, a Swap and Stop it and continue keep the model', () => {
  const start = sessionRequest(task, false, 'haiku')
  const chosen = withStarterSkill(start, 'plan')
  assert.equal(chosen.model, 'haiku')
  assert.equal(chosen.starter_skill, 'plan')
  const swapped = withSwap(chosen, { swap_out_task_id: 9, swap_destination: 'next' })
  assert.equal(swapped.model, 'haiku')
  assert.equal(swapped.starter_skill, 'plan')
  assert.equal(swapped.swap_out_task_id, 9)
  const stopped = withStop(swapped, [4, 5])
  assert.equal(stopped.model, 'haiku')
  assert.equal(stopped.swap_out_task_id, 9)
  assert.deepEqual(stopped.stop_session_task_ids, [4, 5])
})
