import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  newSessionRequest,
  requestTarget,
  sessionRequest,
  withAnswer,
  withStarterSkill,
  withStop,
} from './sessionRequest.ts'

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
  const swapped = withAnswer(chosen, { swap_out_task_id: 9, swap_destination: 'next' })
  assert.equal(swapped.model, 'haiku')
  assert.equal(swapped.starter_skill, 'plan')
  assert.equal(swapped.swap_out_task_id, 9)
  const stopped = withStop(swapped, [4, 5])
  assert.equal(stopped.model, 'haiku')
  assert.equal(stopped.swap_out_task_id, 9)
  assert.deepEqual(stopped.stop_session_task_ids, [4, 5])
})

test('a New session has no Task yet, and sends the Agent and model chosen', () => {
  assert.deepEqual(newSessionRequest(3, 'haiku', 'codex'), {
    taskId: null,
    projectId: 3,
    resume: false,
    stop_session_task_ids: [],
    model: 'haiku',
    agent: 'codex',
  })
  const request = newSessionRequest(3)
  assert.equal('model' in request, false)
  assert.equal('agent' in request, false)
})

test('a New session goes to its Project, without the Task, Project or skill in the body', () => {
  const target = requestTarget(newSessionRequest(3, 'haiku', 'codex'))
  assert.equal(target.path, '/projects/3/new-session')
  assert.deepEqual(target.body, {
    stop_session_task_ids: [],
    model: 'haiku',
    agent: 'codex',
  })
  assert.equal('starter_skill' in target.body, false)
})

test('the answers to a New session keep its Agent and model, and it stays one', () => {
  const asked = withStop(
    withAnswer(newSessionRequest(3, 'haiku', 'codex'), {
      swap_out_task_id: 9,
      swap_destination: 'later',
    }),
    [4],
  )
  const target = requestTarget(asked)
  assert.equal(target.path, '/projects/3/new-session')
  assert.deepEqual(target.body, {
    stop_session_task_ids: [4],
    model: 'haiku',
    agent: 'codex',
    swap_out_task_id: 9,
    swap_destination: 'later',
  })
})

test('a Start and a Resume go to their Task', () => {
  assert.equal(requestTarget(sessionRequest(task, false)).path, '/tasks/7/start')
  assert.equal(requestTarget(sessionRequest(task, true)).path, '/tasks/7/resume')
  assert.deepEqual(requestTarget(sessionRequest(task, false, 'haiku')).body, {
    stop_session_task_ids: [],
    model: 'haiku',
  })
})

test('the answers about open Child Tasks and Queued Runs keep all the request asked for before', () => {
  const swapped = withAnswer(sessionRequest(task, false, 'haiku'), {
    swap_out_task_id: 9,
    swap_destination: 'done',
  })
  const finishing = withAnswer(swapped, { finish_children: 'wontfix' })
  assert.deepEqual(finishing, { ...swapped, finish_children: 'wontfix' })
  assert.deepEqual(withAnswer(finishing, { runs_answered: [114] }), {
    ...finishing,
    runs_answered: [114],
  })
})
