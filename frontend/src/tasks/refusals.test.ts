import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError } from '../api/client.ts'
import type { TaskMove } from './api'
import { actWithRuns, type QueuedRun } from './queuedRuns.ts'
import { isAskedRefusal, moveAct, refusalQuestion, type Question } from './refusals.ts'

type Move = TaskMove & { taskId: number }

const run = (id: number, taskId: number, effect: 'start' | 'cancel' = 'start'): QueuedRun => ({
  id,
  task_id: taskId,
  task_number: taskId,
  task_title: `t${taskId}`,
  effect,
})

const childrenOpen = new ApiError(409, 'T-5 has open Child Tasks', 'children_open', {
  task_id: 5,
  task_title: 'Parent',
  children: [{ id: 6, title: 'Child', column: 'next' }],
})
const nowFull = new ApiError(409, 'Now is full', 'wip_limit_reached', {
  now_tasks: [{ id: 9, title: 'In Now' }],
})
const queuedRuns = (runs: QueuedRun[]) =>
  new ApiError(409, 'Moving T-5 to Done would start …', 'queued_runs', { runs })

/** The API, mocked: answers each move in turn, and keeps what each was sent. */
function api(...answers: (ApiError | 'ok')[]) {
  const sent: Move[] = []
  const send = async (move: Move) => {
    sent.push(move)
    const answer = answers[sent.length - 1]
    if (answer !== 'ok') throw answer
  }
  return { send, sent }
}

/**
 * You, mocked: answer each question in turn, with true to confirm and false to keep things as they
 * are, and keep each question asked.
 */
function you(...answers: boolean[]) {
  const asked: Question[] = []
  const answer = (question: Question) => {
    asked.push(question)
    if (!answers[asked.length - 1]) return
    if (question.kind === 'swap') question.answer({ swap_out_task_id: 9, swap_destination: 'next' })
    else question.answer()
  }
  return { answer, asked }
}

/**
 * A move, sent again with each answer on top of those before, as the Board, the Focus view and a
 * new Task do through `useSessionOpening`. Ends once nothing more is to be sent.
 */
async function moving(server: ReturnType<typeof api>, me: ReturnType<typeof you>, move: Move) {
  let next: Promise<void> | undefined
  try {
    await server.send(move)
    return
  } catch (error) {
    const question = refusalQuestion(error, (more) => {
      next = moving(server, me, { ...move, ...more })
    })
    if (!question) throw error
    me.answer(question)
  }
  await next
}

const toDone: Move = { taskId: 5, column: 'done', position: 0, stop_session: false }

test('a move that affects no Run goes once and asks nothing', async () => {
  const server = api('ok')
  const me = you()
  await moving(server, me, toDone)
  assert.deepEqual(server.sent, [toDone])
  assert.deepEqual(me.asked, [])
})

test('a move answered queued_runs asks about the Runs as a move to Done', async () => {
  const server = api(queuedRuns([run(114, 690)]), 'ok')
  const me = you(true)
  await moving(server, me, toDone)
  const [question] = me.asked
  assert.equal(question.kind, 'runs')
  assert.ok(question.kind === 'runs')
  assert.deepEqual(question.runs, [run(114, 690)])
  assert.equal(actWithRuns(question.act, question.runs), 'Move to Done and start Run 114 on T-690')
  assert.deepEqual(server.sent, [toDone, { ...toDone, runs_answered: [114] }])
})

test('after the Child Tasks and Swap answers, the last move carries all three', async () => {
  const server = api(childrenOpen, nowFull, queuedRuns([run(114, 690)]), 'ok')
  const me = you(true, true, true)
  await moving(server, me, toDone)
  assert.deepEqual(me.asked.map((q) => q.kind), ['children', 'swap', 'runs'])
  assert.deepEqual(server.sent.at(-1), {
    ...toDone,
    finish_children: 'wontfix',
    swap_out_task_id: 9,
    swap_destination: 'next',
    runs_answered: [114],
  })
})

test('Keep the blocker sends nothing more, after any answers before it', async () => {
  const server = api(childrenOpen, queuedRuns([run(114, 690)]), 'ok')
  const me = you(true, false)
  await moving(server, me, toDone)
  assert.equal(server.sent.length, 2)
})

test('a repeated queued_runs asks again with the new list, answered in its place', async () => {
  const server = api(queuedRuns([run(114, 690)]), queuedRuns([run(114, 690), run(116, 691)]), 'ok')
  const me = you(true, true)
  await moving(server, me, toDone)
  assert.deepEqual(
    me.asked.map((q) => q.kind === 'runs' && q.runs.map((r) => r.id)),
    [[114], [114, 116]],
  )
  assert.deepEqual(server.sent.at(-1), { ...toDone, runs_answered: [114, 116] })
})

test('finishing the Child Tasks as wontfix asks with Cancel wording', async () => {
  const server = api(childrenOpen, queuedRuns([run(114, 690, 'cancel')]), 'ok')
  const me = you(true, true)
  await moving(server, me, toDone)
  const question = me.asked[1]
  assert.ok(question.kind === 'runs')
  assert.equal(
    actWithRuns(question.act, question.runs),
    'Finish as wontfix and Cancel Run 114 on T-690',
  )
  assert.equal(
    actWithRuns(moveAct([run(114, 690, 'cancel'), run(116, 691, 'cancel')]), [
      run(114, 690, 'cancel'),
      run(116, 691, 'cancel'),
    ]),
    'Finish as wontfix and Cancel Runs 114 and 116',
  )
  assert.deepEqual(server.sent.at(-1), {
    ...toDone,
    finish_children: 'wontfix',
    runs_answered: [114],
  })
})

test('the refusals asked about are no error to show; any other is', async () => {
  assert.equal(isAskedRefusal(queuedRuns([run(114, 690)])), true)
  assert.equal(isAskedRefusal(childrenOpen), true)
  assert.equal(isAskedRefusal(nowFull), true)
  assert.equal(isAskedRefusal(new ApiError(409, 'busy', 'project_busy')), false)
  const server = api(new ApiError(404, 'gone'))
  await assert.rejects(moving(server, you(), toDone), /gone/)
})

test('a Now over its limit asks nothing, as no Swap can make room', () => {
  const overLimit = new ApiError(409, 'Now holds 3 Tasks …', 'now_over_limit', { cap: 1 })
  assert.equal(isAskedRefusal(overLimit), false)
})
