import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  cardPriority,
  priorityChoices,
  priorityText,
  trackLine,
  type PriorityOfTask,
} from './priority.ts'

const task = (given: Partial<PriorityOfTask>): PriorityOfTask => ({
  priority: 'normal',
  priority_source: 'default',
  own_priority: null,
  priority_parent_number: null,
  track: null,
  ...given,
})

test('the Priority names each source', () => {
  assert.equal(
    priorityText(task({ priority: 'urgent', priority_source: 'task', own_priority: 'urgent' })),
    'Urgent, set by you',
  )
  assert.equal(
    priorityText(task({ priority: 'high', priority_source: 'track', track: 'bug' })),
    'High, from Track bug',
  )
  assert.equal(
    priorityText(task({ priority: 'low', priority_source: 'parent', priority_parent_number: 40 })),
    'Low, from the Parent Run of T-40',
  )
  assert.equal(
    priorityText(task({ priority: 'low', priority_source: 'parent' })),
    'Low, from the Parent Run',
  )
  assert.equal(priorityText(task({})), 'Normal, as the Task is untriaged')
})

test('the Track is named apart where the source does not name it', () => {
  assert.equal(trackLine(task({ priority_source: 'track', track: 'bug' })), null)
  assert.equal(trackLine(task({ priority_source: 'task', track: 'bug' })), 'Track: bug')
  assert.equal(trackLine(task({ priority_source: 'parent', track: 'bug' })), 'Track: bug')
  assert.equal(trackLine(task({})), null)
  assert.equal(trackLine(task({ priority_source: 'task' })), 'Track: untriaged')
})

test('a Card says a level only where the Task has its own', () => {
  assert.equal(cardPriority(task({ priority: 'high', priority_source: 'track', track: 'bug' })), null)
  assert.equal(cardPriority(task({ priority: 'high', priority_source: 'parent' })), null)
  assert.equal(cardPriority(task({ own_priority: 'urgent' })), 'Urgent priority')
  // Set to Normal is set all the same.
  assert.equal(cardPriority(task({ own_priority: 'normal' })), 'Normal priority')
})

test('the choices are going back, then the levels, highest first, with the one set marked', () => {
  const choices = priorityChoices(task({ own_priority: 'high', track: 'bug' }))
  assert.deepEqual(
    choices.map((choice) => [choice.value, choice.label, choice.chosen]),
    [
      [null, 'From Track bug', false],
      ['urgent', 'Urgent', false],
      ['high', 'High', true],
      ['normal', 'Normal', false],
      ['low', 'Low', false],
    ],
  )
})

test('going back is named by what it goes back to', () => {
  const back = (given: Partial<PriorityOfTask>) => priorityChoices(task(given))[0]
  assert.equal(back({ priority_source: 'track', track: 'bug' }).label, 'From Track bug')
  assert.equal(back({ priority_source: 'track', track: 'bug' }).chosen, true)
  assert.equal(back({ priority_source: 'parent' }).label, 'From the Parent Run')
  assert.equal(back({}).label, 'None of its own')
  assert.equal(back({ own_priority: 'low', priority_source: 'task' }).label, 'None of its own')
  // A Child Task with an unfinished Run may go back to its Parent Run's, which no read says.
  const child = { own_priority: 'low', priority_source: 'task', track: 'bug' } as const
  assert.equal(
    back({ ...child, parent_id: 3, has_unfinished_run: true }).label,
    'None of its own',
  )
  assert.equal(back({ ...child, parent_id: 3 }).label, 'From Track bug')
})
