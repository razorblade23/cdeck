import assert from 'node:assert/strict'
import { test } from 'node:test'
import { captureFailure, captureProject } from './captureProject.ts'

test('there is no Project until there is a default, which is then taken', () => {
  assert.equal(captureProject(undefined, null, false), undefined)
  assert.equal(captureProject(undefined, 2, false), 2)
})

test('a Project once taken or chosen stays, "No project" included', () => {
  assert.equal(captureProject(2, 3, false), 2)
  assert.equal(captureProject(2, null, false), 2)
  assert.equal(captureProject(null, 3, false), null)
})

test('no default is taken while the Idea is saved', () => {
  assert.equal(captureProject(undefined, 2, true), undefined)
})

test('a failed save says whether cdeck was reached', () => {
  assert.equal(
    captureFailure(new TypeError('Failed to fetch')),
    "Could not save the Idea: cdeck can't be reached. Try again.",
  )
  assert.equal(
    captureFailure(new Error('Project not found')),
    'Could not save the Idea: Project not found',
  )
})

test('a save that timed out says that the Idea may be saved all the same', () => {
  assert.equal(
    captureFailure(new DOMException('The operation timed out', 'TimeoutError')),
    "Could not save the Idea: cdeck didn't answer in time. It may still have saved it: check the Inbox first.",
  )
})
