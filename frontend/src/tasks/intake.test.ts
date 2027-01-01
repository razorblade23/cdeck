import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Task } from './api'
import {
  emptiedIntake,
  filterIntake,
  intakeCards,
  intakeHolder,
  readState,
  sameText,
  takenMessage,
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

test('what is said once a Task is taken on', () => {
  const later = { column: 'later', parent_id: null } as const
  const run = { id: 5, workflow_name: 'Triage', state: 'running' }
  assert.equal(
    takenMessage({ task: later, run, no_run_reason: null }),
    'Taken on. It is in Later, and Triage began.',
  )
  assert.equal(
    takenMessage({ task: later, run: { ...run, state: 'queued' }, no_run_reason: null }),
    'Taken on. It is in Later, and Triage is Queued.',
  )
  assert.equal(
    takenMessage({ task: later, run: null, no_run_reason: 'No Triage Workflow.' }),
    'Taken on. It is in Later. No Run began: No Triage Workflow.',
  )
  assert.equal(
    takenMessage({ task: { column: 'later', parent_id: 3 }, run: null, no_run_reason: null }),
    'Taken on. It is Open.',
  )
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
