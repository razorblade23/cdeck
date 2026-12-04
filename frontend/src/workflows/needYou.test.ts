import assert from 'node:assert/strict'
import { test } from 'node:test'
import { needYouButton, needYouRows, workflowsBadge } from './needYou.ts'

const run = (run_id: number, state: string, task_title = `Task ${run_id}`) => ({
  run_id,
  task_id: run_id * 10,
  project_id: 1,
  task_title,
  workflow_name: 'Triage',
  state,
})

test('there is no button while no Run needs you, or before the list is read', () => {
  assert.equal(needYouButton([]), null)
  assert.equal(needYouButton(undefined), null)
})

test('the button shows the count of Runs that need you', () => {
  assert.deepEqual(needYouButton([run(1, 'at_gate'), run(2, 'failed'), run(3, 'at_gate')]), {
    text: '◆ 3',
    label: '3 Runs need you',
  })
})

test('the label of a single Run is in the singular', () => {
  assert.deepEqual(needYouButton([run(1, 'failed')]), { text: '◆ 1', label: '1 Run needs you' })
})

test('the rows give the Task, the Workflow and the state in the words of the glossary', () => {
  assert.deepEqual(needYouRows([run(4, 'at_gate', 'Fix it'), run(5, 'failed', 'Ship it')]), [
    { runId: 4, taskTitle: 'Fix it', workflowName: 'Triage', stateLabel: 'At a Gate' },
    { runId: 5, taskTitle: 'Ship it', workflowName: 'Triage', stateLabel: 'Failed' },
  ])
})

test('an Asking Run is listed as having questions', () => {
  assert.deepEqual(needYouRows([run(6, 'asking', 'Plan it')]), [
    { runId: 6, taskTitle: 'Plan it', workflowName: 'Triage', stateLabel: 'Has questions' },
  ])
})

test('the Workflows badge counts only the Runs At a Gate or Asking, and is null at zero or unread', () => {
  assert.equal(workflowsBadge(undefined), null)
  assert.equal(workflowsBadge([]), null)
  assert.equal(workflowsBadge([run(1, 'failed')]), null)
  assert.deepEqual(workflowsBadge([run(1, 'at_gate'), run(2, 'failed'), run(3, 'at_gate')]), {
    text: '2',
    label: '2 Runs At a Gate',
  })
  assert.deepEqual(workflowsBadge([run(1, 'at_gate')]), { text: '1', label: '1 Run At a Gate' })
})

test('the Workflows badge includes the Asking Runs, and its label tells them apart', () => {
  assert.deepEqual(workflowsBadge([run(1, 'asking')]), { text: '1', label: '1 Run with questions' })
  assert.deepEqual(workflowsBadge([run(1, 'asking'), run(2, 'at_gate'), run(3, 'asking')]), {
    text: '3',
    label: '1 Run At a Gate, 2 Runs with questions',
  })
})
