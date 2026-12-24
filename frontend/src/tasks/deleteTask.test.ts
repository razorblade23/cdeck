import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError } from '../api/client.ts'
import { deleteTaskPath } from './deleteTask.ts'
import { askingAboutRuns, deleteQuestion, actWithRuns, type QueuedRun } from './queuedRuns.ts'

const run = (id: number, taskId: number): QueuedRun => ({
  id,
  task_id: taskId,
  task_number: taskId,
  task_title: `t${taskId}`,
  effect: 'start',
})

const confirmed = { stopSession: false, discardUnfinished: false }

/** The delete API, mocked: answers each DELETE in turn, and keeps the path each was sent to. */
function api(...answers: (QueuedRun[] | 'ok')[]) {
  const sent: string[] = []
  const send = async (runsAnswered: number[] | undefined) => {
    sent.push(deleteTaskPath(700, { ...confirmed, runsAnswered }))
    const answer = answers[sent.length - 1]
    if (answer === 'ok') return undefined
    throw new ApiError(409, 'Deleting T-700 would start …', 'queued_runs', {
      reason: 'queued_runs',
      runs: answer,
    })
  }
  return { send, sent }
}

/** You, mocked: give the answers in turn, and keep the Runs each question named. */
function you(...answers: boolean[]) {
  const asked: QueuedRun[][] = []
  const ask = async (runs: QueuedRun[]) => {
    asked.push(runs)
    return answers[asked.length - 1]
  }
  return { ask, asked }
}

test('the delete path carries each confirmation, and every Run answered', () => {
  assert.equal(deleteTaskPath(700, confirmed), '/tasks/700')
  assert.equal(
    deleteTaskPath(700, { stopSession: true, discardUnfinished: true, children: 'delete' }),
    '/tasks/700?stop_session=true&discard_unfinished=true&children=delete',
  )
  assert.equal(
    deleteTaskPath(700, { ...confirmed, runsAnswered: [114, 116] }),
    '/tasks/700?runs_answered=114&runs_answered=116',
  )
})

test('the delete heading and button name the Task and the Runs it would start', () => {
  assert.equal(
    deleteQuestion('Ship it', [run(114, 690)]),
    'Delete "Ship it"? It would start Run 114 on T-690',
  )
  assert.equal(
    deleteQuestion('Ship it', [run(114, 690), run(116, 691)]),
    'Delete "Ship it"? It would start Runs 114 and 116',
  )
  assert.equal(actWithRuns('Delete', [run(114, 690)]), 'Delete and start Run 114 on T-690')
  assert.equal(actWithRuns('Delete', [run(114, 690), run(116, 691)]), 'Delete and start Runs 114 and 116')
})

test('with no Run affected, one DELETE goes and nothing is asked', async () => {
  const server = api('ok')
  const me = you()
  assert.deepEqual(await askingAboutRuns(server.send, me.ask), { done: true, value: undefined })
  assert.deepEqual(server.sent, ['/tasks/700'])
  assert.deepEqual(me.asked, [])
})

test('Keep the blocker sends no further DELETE', async () => {
  const server = api([run(114, 690)])
  const me = you(false)
  assert.deepEqual(await askingAboutRuns(server.send, me.ask), { done: false })
  assert.deepEqual(server.sent, ['/tasks/700'])
})

test('confirming sends the DELETE again with every Run answered', async () => {
  const server = api([run(114, 690), run(116, 691)], 'ok')
  const me = you(true)
  assert.deepEqual((await askingAboutRuns(server.send, me.ask)).done, true)
  assert.deepEqual(server.sent, ['/tasks/700', '/tasks/700?runs_answered=114&runs_answered=116'])
})

test('a repeated refusal asks again with the new list', async () => {
  const server = api([run(114, 690)], [run(114, 690), run(116, 691)], 'ok')
  const me = you(true, true)
  assert.deepEqual((await askingAboutRuns(server.send, me.ask)).done, true)
  assert.deepEqual(me.asked, [[run(114, 690)], [run(114, 690), run(116, 691)]])
  assert.deepEqual(server.sent, [
    '/tasks/700',
    '/tasks/700?runs_answered=114',
    '/tasks/700?runs_answered=114&runs_answered=116',
  ])
})
