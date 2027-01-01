import assert from 'node:assert/strict'
import { test } from 'node:test'
import { QueryClient, QueryObserver } from '@tanstack/react-query'
import type { Task } from './api'
import {
  emptiedIntake,
  filterIntake,
  intakeButtons,
  intakeCards,
  intakeHolder,
  markTakeOn,
  readState,
  sameText,
  takeOnLine,
  textKey,
} from './intake.ts'

const label = (name: string) => ({ name, origin: 'user', created_at: '' }) as const
const choice = (id: number, column: Task['column']) => ({
  id,
  number: id,
  title: `Task ${id}`,
  column,
})

function task(id: number, more: Partial<Task> = {}): Task {
  return {
    id,
    number: id,
    title: `Task ${id}`,
    column: 'intake',
    ancestors: [],
    ancestor_ids: [],
    parent_id: null,
    labels: [],
    ...more,
  } as Task
}

const under = (above: Task['ancestors']) => ({
  parent_id: above.at(-1)!.id,
  ancestors: above,
  ancestor_ids: above.map((a) => a.id),
})

test('a Task is in Intake by its own Column or that of a Task above it, the topmost holding it', () => {
  assert.equal(intakeHolder(task(1))?.id, 1)
  assert.equal(intakeHolder(task(2, { column: 'later', ...under([choice(1, 'intake')]) }))?.id, 1)
  assert.equal(
    intakeHolder(task(3, under([choice(1, 'next'), choice(2, 'intake')])))?.id,
    2,
  )
  assert.equal(intakeHolder(task(4, { column: 'later' })), null)
  assert.equal(intakeHolder(task(5, { column: 'done', ...under([choice(1, 'intake')]) })), null)
})

test('a Child Task inside a Parent in Intake has no Card there, one under a taken-on parent has', () => {
  const found = intakeCards([
    task(1),
    task(2, under([choice(1, 'intake')])),
    task(3, under([choice(9, 'next')])),
  ])

  assert.deepEqual(found.map((t) => t.id), [1, 3])
})

test('the Label filter counts Child Tasks and shows one after the Task that holds it', () => {
  const tasks = [
    task(1),
    task(4, { labels: [label('bug')] }),
    task(2, { labels: [label('bug')], ...under([choice(1, 'intake')]) }),
  ]

  const found = filterIntake(tasks, ['bug'])

  assert.deepEqual(found.cards.map((t) => t.id), [2, 4])
  assert.equal(found.total, 3)
})

const approved = {
  title: 'T',
  body: 'B',
  comments: [{ author: 'octocat', text: 'hello' }],
  notes: [{ author: 'user', text: 'a note', id: 1 }],
}
const comments = [{ author: 'octocat', text: 'hello', created_at: 'x' }]
const notes = [{ author: 'user', text: 'a note', id: 1 }]

test('the text on screen is the approved text only with the same Comments and Notes', () => {
  assert.equal(sameText(approved, comments, notes), true)
  assert.equal(sameText(approved, [], notes), false)
  assert.equal(sameText(approved, comments, [{ author: 'agent', text: 'a note' }]), false)
  // A Local Task has no Comments to read.
  assert.equal(sameText({ ...approved, comments: [] }, undefined, notes), true)
})

test('a Note whose Category or Superseded mark differs is another text', () => {
  const marked = { ...notes[0], category: 'spec', superseded_by: 'T-9' }
  const text = { ...approved, notes: [marked] }
  const superseded = { note_id: null, task_number: 9 }
  const shown = { ...notes[0], category: 'spec', superseded }
  assert.equal(sameText(text, comments, [shown]), true)
  assert.equal(sameText(text, comments, [{ ...shown, category: 'brief' }]), false)
  assert.equal(sameText(text, comments, [{ ...shown, superseded: null }]), false)
  assert.notEqual(textKey(text), textKey(approved))
})

test('any part of the text changes its key', () => {
  assert.notEqual(textKey(approved), textKey({ ...approved, body: 'C' }))
  assert.notEqual(textKey(approved), textKey({ ...approved, notes: [] }))
  assert.equal(textKey(approved), textKey({ ...approved }))
})

test('the press is offered once the text is on screen, and not after it changed until it is read', () => {
  const ready = { loaded: true, matches: true, key: 'a', seen: 'a' }
  assert.equal(readState({ ...ready, loaded: false }), 'loading')
  assert.equal(readState(ready), 'ready')
  assert.equal(readState({ ...ready, seen: null }), 'loading')
  assert.equal(readState({ ...ready, key: 'b' }), 'changed')
  assert.equal(readState({ ...ready, matches: false }), 'changed')
  // While it is being read again nothing is ready, and nothing is called changed.
  assert.equal(readState({ ...ready, loaded: false, key: 'b' }), 'loading')
})

test('a Card says that its Task is being taken on, or why it was not, and else nothing', () => {
  assert.equal(takeOnLine(task(1)), null)
  assert.equal(takeOnLine(task(1, { take_on: null })), null)
  assert.deepEqual(takeOnLine(task(1, { take_on: { state: 'taking_on' } })), {
    waiting: true,
    text: 'Taking on…',
  })
  assert.deepEqual(takeOnLine(task(2, { take_on: { state: 'taking_on', with_number: 1 } })), {
    waiting: true,
    text: 'Taking on… with T-1',
  })
  const refused = { state: 'not_taken_on', reason: 'issue_not_open', message: '#4 is closed.' }
  assert.deepEqual(takeOnLine(task(1, { take_on: refused as Task['take_on'] })), {
    waiting: false,
    text: 'Not taken on: #4 is closed.',
  })
})

test('Take on and Turn down are off while the Task is being taken on, not once it was refused', () => {
  const read = { state: 'ready', canTurnDown: true, pending: false } as const
  const both = { takeOn: true, turnDown: true }
  const neither = { takeOn: false, turnDown: false }

  assert.deepEqual(intakeButtons(task(1), read), both)
  assert.deepEqual(intakeButtons(task(1, { take_on: { state: 'taking_on' } }), read), neither)
  assert.deepEqual(intakeButtons(task(1, { take_on: { state: 'not_taken_on' } }), read), both)
  const along = { state: 'taking_on', with_number: 2 } as const
  assert.deepEqual(intakeButtons(task(1, { take_on: along }), read), neither)
  assert.deepEqual(intakeButtons(task(1), { ...read, pending: true }), neither)
  assert.deepEqual(intakeButtons(task(1), { ...read, state: 'loading' }), {
    takeOn: false,
    turnDown: true,
  })
  assert.deepEqual(intakeButtons(task(1), { ...read, canTurnDown: false }), {
    takeOn: true,
    turnDown: false,
  })
})

test('an open Intake folds once it is emptied, not while the board is still being read', () => {
  const read = { loaded: true, hasIntake: false, isPlaceholderData: false, isFetching: false }

  assert.equal(emptiedIntake(read), true)
  assert.equal(emptiedIntake({ ...read, hasIntake: true }), false)
  assert.equal(emptiedIntake({ ...read, loaded: false }), false)
  assert.equal(emptiedIntake({ ...read, isPlaceholderData: true }), false)
  // A board kept from an earlier visit, being read again, as when the Desk has just asked for it.
  assert.equal(emptiedIntake({ ...read, isFetching: true }), false)
})

// The mark of a Take on, set from the answer of the press, before the Board is read again.

const BOARD = ['board', 1]
const OPENED = ['board', 'task', 1]
const TAKING_ON = { state: 'taking_on' } as const
const board = (...intake: Task[]) => ({ intake, next: [] as Task[] })
const marks = (client: QueryClient) =>
  client.getQueryData<ReturnType<typeof board>>(BOARD)!.intake.map((one) => takeOnLine(one)?.text)

/** A reading under way: `answer` says what it found. */
function reading<T>(client: QueryClient, queryKey: unknown[]) {
  let answer!: (data: T) => void
  const done = client
    .fetchQuery({ queryKey, queryFn: () => new Promise<T>((resolve) => (answer = resolve)) })
    .catch(() => {}) // dropped
  return { answer: (data: T) => (answer(data), done) }
}

test('an accepted press marks the Card and the opened Task from its answer', async () => {
  const client = new QueryClient()
  client.setQueryData(BOARD, board(task(1), task(2)))
  client.setQueryData(OPENED, task(1))
  client.setQueryData(['board', 'notes', 1], [{ id: 1, text: 'A Note' }])

  await markTakeOn(client, 1, TAKING_ON)

  assert.deepEqual(marks(client), ['Taking on…', undefined])
  assert.deepEqual(client.getQueryData<Task>(OPENED)!.take_on, TAKING_ON)
  assert.deepEqual(client.getQueryData(['board', 'notes', 1]), [{ id: 1, text: 'A Note' }])
})

test('the Board on screen is read again, and the press does not wait for it', async (t) => {
  const client = new QueryClient()
  t.after(() => client.clear())
  client.setQueryData(BOARD, board(task(1)))
  let readings = 0
  const queryFn = () => {
    readings++
    return new Promise<never>(() => {}) // slow: no answer comes
  }
  const onScreen = new QueryObserver(client, { queryKey: BOARD, queryFn, staleTime: Infinity })
  t.after(onScreen.subscribe(() => {}))

  await markTakeOn(client, 1, TAKING_ON)

  assert.equal(readings, 1)
  assert.deepEqual(marks(client), ['Taking on…'])
})

test('a Task that has left Intake already gets no mark', async () => {
  const client = new QueryClient()
  client.setQueryData(OPENED, task(1, { column: 'later' }))
  await markTakeOn(client, 1, TAKING_ON)
  assert.equal(client.getQueryData<Task>(OPENED)!.take_on, undefined)
})

test('a reading that began before the answer does not take the mark off', async () => {
  const client = new QueryClient()
  client.setQueryData(BOARD, board(task(1)))
  client.setQueryData(OPENED, task(1))
  const older = reading(client, BOARD)
  const olderTask = reading(client, OPENED)

  await markTakeOn(client, 1, TAKING_ON)
  await older.answer(board(task(1)))
  await olderTask.answer(task(1))

  assert.deepEqual(marks(client), ['Taking on…'])
  assert.deepEqual(client.getQueryData<Task>(OPENED)!.take_on, TAKING_ON)
})

test('a later reading decides, so that a Take on that has ended leaves no mark', async () => {
  const client = new QueryClient()
  client.setQueryData(BOARD, board(task(1)))
  await markTakeOn(client, 1, TAKING_ON)

  await reading<ReturnType<typeof board>>(client, BOARD).answer(board(task(1)))
  assert.deepEqual(marks(client), [undefined])

  await markTakeOn(client, 1, TAKING_ON)
  await reading<ReturnType<typeof board>>(client, BOARD).answer(board())
  assert.deepEqual(marks(client), [])
})
