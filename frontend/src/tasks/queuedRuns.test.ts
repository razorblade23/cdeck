import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError } from '../api/client.ts'
import {
  actWithRuns,
  askingAboutRuns,
  queuedRunsRefusal,
  runsQuestion,
  type QueuedRun,
} from './queuedRuns.ts'

const run = (id: number, taskId: number, effect: 'start' | 'cancel' = 'start'): QueuedRun => ({
  id,
  task_id: taskId,
  task_number: taskId,
  task_title: `t${taskId}`,
  effect,
})

const refusal = (runs: QueuedRun[]) =>
  new ApiError(409, 'Removing T-700 as a blocker of T-690 would start …', 'queued_runs', {
    reason: 'queued_runs',
    runs,
  })

/** The API, mocked: answers each request in turn, and keeps what each was sent. */
function api(...answers: (QueuedRun[] | 'ok' | Error)[]) {
  const sent: (number[] | undefined)[] = []
  const send = async (answered: number[] | undefined) => {
    sent.push(answered)
    const answer = answers[sent.length - 1]
    if (answer === 'ok') return 'saved'
    if (answer instanceof Error) throw answer
    throw refusal(answer)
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

test('a refusal for Queued Runs carries them; any other error is not one', () => {
  assert.deepEqual(queuedRunsRefusal(refusal([run(114, 690)])), [run(114, 690)])
  assert.equal(queuedRunsRefusal(new ApiError(409, 'loop', 'blocker_loop')), null)
  assert.equal(queuedRunsRefusal(new Error('offline')), null)
})

test('the act button names the act and what it does to each Run', () => {
  assert.equal(actWithRuns('Remove', [run(114, 690)]), 'Remove and start Run 114 on T-690')
  assert.equal(
    actWithRuns('Remove', [run(114, 690), run(116, 691)]),
    'Remove and start Runs 114 and 116',
  )
  assert.equal(
    actWithRuns('Remove', [run(114, 690), run(116, 691), run(118, 692)]),
    'Remove and start Runs 114, 116 and 118',
  )
  assert.equal(
    actWithRuns('Finish as wontfix', [run(114, 690, 'cancel')]),
    'Finish as wontfix and Cancel Run 114 on T-690',
  )
  assert.equal(
    actWithRuns('Finish as wontfix', [run(114, 690, 'cancel'), run(116, 691)]),
    'Finish as wontfix and Cancel Run 114 on T-690 and start Run 116 on T-691',
  )
})

test('the question names what happens to the Runs', () => {
  assert.equal(runsQuestion([run(114, 690)]), 'Start Run 114 on T-690?')
  assert.equal(runsQuestion([run(114, 690, 'cancel'), run(116, 691, 'cancel')]), 'Cancel Runs 114 and 116?')
})

test('with no Run affected, the request goes once and nothing is asked', async () => {
  const server = api('ok')
  const me = you()
  assert.deepEqual(await askingAboutRuns(server.send, me.ask), { done: true, value: 'saved' })
  assert.deepEqual(server.sent, [undefined])
  assert.deepEqual(me.asked, [])
})

test('Keep the blocker sends nothing more', async () => {
  const server = api([run(114, 690)])
  const me = you(false)
  assert.deepEqual(await askingAboutRuns(server.send, me.ask), { done: false })
  assert.deepEqual(server.sent, [undefined])
  assert.deepEqual(me.asked, [[run(114, 690)]])
})

test('confirming sends the request again with the Runs answered', async () => {
  const server = api([run(114, 690), run(116, 691)], 'ok')
  const me = you(true)
  assert.deepEqual(await askingAboutRuns(server.send, me.ask), { done: true, value: 'saved' })
  assert.deepEqual(server.sent, [undefined, [114, 116]])
})

test('a second refusal, as the Runs grew, asks again with the new list', async () => {
  const server = api([run(114, 690)], [run(114, 690), run(116, 691)], 'ok')
  const me = you(true, true)
  assert.deepEqual(await askingAboutRuns(server.send, me.ask), { done: true, value: 'saved' })
  assert.deepEqual(me.asked, [[run(114, 690)], [run(114, 690), run(116, 691)]])
  assert.deepEqual(server.sent, [undefined, [114], [114, 116]])
})

test('any other refusal is passed on', async () => {
  const server = api(new ApiError(409, 'loop', 'blocker_loop'))
  await assert.rejects(askingAboutRuns(server.send, you().ask), /loop/)
})
