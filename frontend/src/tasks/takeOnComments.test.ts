import assert from 'node:assert/strict'
import { test } from 'node:test'
import { commentsOfTakeOn, issueNotOpen } from './takeOnComments.ts'

const notOpen = Object.assign(new Error('Issue #2 is not open.'), { reason: 'issue_not_open' })
const unreadable = Object.assign(new Error('GitHub did not answer.'), {
  reason: 'github_unreadable',
})
const answered = { isFetching: false, isPending: false, isPlaceholderData: false, error: null }
const read = (text: string) => ({
  comments: [{ author: 'hubot', created_at: '2026-12-01T10:00:00Z', text }],
  hidden_count: 1,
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
  const sheet = { ...answered, refetch: () => 'read' }
  const first = read('Me too.')
  const second = read('And this.')

  assert.equal(commentsOfTakeOn(sheet, second, first).data, second)
  const failed = commentsOfTakeOn({ ...sheet, error: unreadable }, undefined, first)
  assert.equal(failed.data, first)
  assert.equal(failed.error, unreadable)
  assert.equal(failed.refetch(), 'read')
})

test('the Comments are loading until the reading has answered, and while it reads again', () => {
  const sheet = { ...answered, refetch: () => undefined }

  assert.equal(commentsOfTakeOn({ ...sheet, isPending: true }, undefined, undefined).isFetching, true)
  assert.equal(commentsOfTakeOn({ ...sheet, isFetching: true }, read('a'), undefined).isFetching, true)
  assert.equal(commentsOfTakeOn(sheet, read('a'), undefined).isFetching, false)
})
