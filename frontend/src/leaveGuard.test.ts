import assert from 'node:assert/strict'
import { test } from 'node:test'
import { mayLeave, setLeaveGuard } from './leaveGuard.ts'

test('with nothing unsaved one may leave', () => {
  assert.equal(mayLeave(), true)
})

test('a guard is asked each time, and answers', () => {
  const answers = [false, true]
  const release = setLeaveGuard(() => answers.shift()!)
  assert.equal(mayLeave(), false)
  assert.equal(mayLeave(), true)
  assert.deepEqual(answers, [])
  release()
})

test('a released guard is asked no more', () => {
  const release = setLeaveGuard(() => false)
  release()
  assert.equal(mayLeave(), true)
})

test('releasing an earlier guard leaves a later one', () => {
  const first = setLeaveGuard(() => true)
  const second = setLeaveGuard(() => false)
  first()
  assert.equal(mayLeave(), false)
  second()
})
