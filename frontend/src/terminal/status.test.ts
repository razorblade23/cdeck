import assert from 'node:assert/strict'
import { test } from 'node:test'
import { shouldOpenNewSession } from './status.ts'

const fresh = {
  status: { kind: 'ended' as const },
  endedAt: 1000,
  hasSession: true as boolean | null | undefined,
  updatedAt: 1500,
  opening: false,
}

test('fresh data of a Session reconnects an ended Terminal', () => {
  assert.equal(shouldOpenNewSession(fresh), true)
})

test('it reconnects one that had no Session too', () => {
  assert.equal(shouldOpenNewSession({ ...fresh, status: { kind: 'no_session' } }), true)
})

test('data from before the ending, or from its very moment, does not', () => {
  assert.equal(shouldOpenNewSession({ ...fresh, updatedAt: 900 }), false)
  assert.equal(shouldOpenNewSession({ ...fresh, updatedAt: 1000 }), false)
})

test('a Task with no Session, or not known to have one, does not', () => {
  assert.equal(shouldOpenNewSession({ ...fresh, hasSession: false }), false)
  assert.equal(shouldOpenNewSession({ ...fresh, hasSession: null }), false)
  assert.equal(shouldOpenNewSession({ ...fresh, hasSession: undefined }), false)
})

test('an ending not yet noted does not', () => {
  assert.equal(shouldOpenNewSession({ ...fresh, endedAt: null }), false)
})

test('an opening under way does not, and the same data does once it is over', () => {
  assert.equal(shouldOpenNewSession({ ...fresh, opening: true }), false)
  assert.equal(shouldOpenNewSession({ ...fresh, opening: false }), true)
})

test('a Task not found does not', () => {
  assert.equal(shouldOpenNewSession({ ...fresh, status: { kind: 'task_not_found' } }), false)
})

test('a Session shown live or reconnecting does not', () => {
  assert.equal(shouldOpenNewSession({ ...fresh, status: null }), false)
  assert.equal(shouldOpenNewSession({ ...fresh, status: { kind: 'reconnecting' } }), false)
})
