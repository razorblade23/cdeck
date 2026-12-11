import assert from 'node:assert/strict'
import { test } from 'node:test'
import { canOpenPullRequest, pullRequestOffer, pullRequestRequest } from './pullRequest.ts'

const state = (changes: Record<string, unknown> = {}) => ({
  available: true,
  url: null,
  disabled_reason: null,
  warning: null,
  title: 'A title',
  body: '',
  ...changes,
})

test('nothing is offered before the state is known', () => {
  assert.deepEqual(pullRequestOffer(undefined), { kind: 'hidden' })
})

test('nothing is offered for a Project without a GitHub repo', () => {
  assert.deepEqual(pullRequestOffer(state({ available: false })), { kind: 'hidden' })
})

test('a Pull request GitHub shows is offered as a link, not as another to open', () => {
  const offer = pullRequestOffer(state({ url: 'https://github.com/o/a/pull/1' }))
  assert.deepEqual(offer, { kind: 'link', url: 'https://github.com/o/a/pull/1' })
})

test('a Task that may not be given one gets the action disabled, with the reason', () => {
  const offer = pullRequestOffer(state({ disabled_reason: 'The Worktree of this Task is gone.' }))
  assert.deepEqual(offer, { kind: 'disabled', reason: 'The Worktree of this Task is gone.' })
})

test('a Parent Task whose Run is unfinished gets the action disabled', () => {
  const reason = 'This Task has an unfinished Run: wait for it to end.'
  const offer = pullRequestOffer(state({ disabled_reason: reason, body: 'Closes #5\nCloses #7' }))
  assert.deepEqual(offer, { kind: 'disabled', reason })
})

test('an eligible Task gets the action', () => {
  assert.deepEqual(pullRequestOffer(state()), { kind: 'open' })
})

test('the dialog sends the title trimmed and the body as it is', () => {
  assert.deepEqual(pullRequestRequest('  Fix it \n', 'Closes #1\n'), {
    title: 'Fix it',
    body: 'Closes #1\n',
  })
})

test('the dialog does not confirm without a title', () => {
  assert.equal(canOpenPullRequest('   '), false)
  assert.equal(canOpenPullRequest('x'), true)
})
