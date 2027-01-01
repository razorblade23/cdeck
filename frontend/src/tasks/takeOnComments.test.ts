import assert from 'node:assert/strict'
import { test } from 'node:test'
import { commentsComeWithText, commentsOfTakeOn, issueNotOpen } from './takeOnComments.ts'

const notOpen = Object.assign(new Error('Issue #2 is not open.'), { reason: 'issue_not_open' })
const unreadable = Object.assign(new Error('GitHub did not answer.'), {
  reason: 'github_unreadable',
})
const answered = { isFetching: false, isPending: false, isPlaceholderData: false, error: null }
const read = (text: string) => ({
  comments: [{ author: 'hubot', created_at: '2026-12-01T10:00:00Z', text }],
  hidden_count: 1,
})

test('only a Linked Task that can be taken on by itself gets its Comments with its text', () => {
  const task = { own: true, linked: true, notOpen: false }

  assert.equal(commentsComeWithText(task), true)
  // A Child Task held by its Parent Task, or a Task outside Intake, has no such reading.
  assert.equal(commentsComeWithText({ ...task, own: false }), false)
  assert.equal(commentsComeWithText({ ...task, linked: false }), false)
  assert.equal(commentsComeWithText({ ...task, notOpen: true }), false)
})

test('a reading refused for a closed Issue leaves the Comments to be read by themselves', () => {
  assert.equal(issueNotOpen(false, { ...answered, error: notOpen }), true)
  assert.equal(issueNotOpen(false, { ...answered, error: unreadable }), false)
  // Reopened: the next reading answers, and carries the Comments again.
  assert.equal(issueNotOpen(true, answered), false)
})

test('only an answer says whether the Issue is open', () => {
  assert.equal(issueNotOpen(true, { ...answered, isFetching: true }), true)
  assert.equal(issueNotOpen(true, { ...answered, isPending: true }), true)
  assert.equal(issueNotOpen(true, { ...answered, isPlaceholderData: true }), true)
})

test('the timeline has the Comments of the reading, and keeps them where the next one fails', () => {
  const first = read('Me too.')
  const second = read('And this.')

  assert.equal(commentsOfTakeOn(answered, second, first).data, second)
  const failed = commentsOfTakeOn({ ...answered, error: unreadable }, undefined, first)
  assert.equal(failed.data, first)
  assert.equal(failed.error, unreadable)
})

test('the Comments are loading until the reading has answered, and while it reads again', () => {
  assert.equal(commentsOfTakeOn({ ...answered, isPending: true }, undefined, undefined).isFetching, true)
  assert.equal(commentsOfTakeOn({ ...answered, isFetching: true }, read('a'), undefined).isFetching, true)
  assert.equal(commentsOfTakeOn(answered, read('a'), undefined).isFetching, false)
  // Read again because the Task changed, as by a new Note: the Comments just stay.
  const behind = { ...answered, isFetching: true, isPlaceholderData: true }
  assert.equal(commentsOfTakeOn(behind, read('a'), undefined).isFetching, false)
})
