import assert from 'node:assert/strict'
import { test } from 'node:test'
import { departure, mayLeave, setLeaveGuard } from './leaveGuard.ts'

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

test('you are asked only where the address changes, and may stay', () => {
  let asked = 0
  let answer = false
  const release = setLeaveGuard(() => {
    asked++
    return answer
  })
  // As going back from something open over the page does, or going to where you are.
  assert.equal(departure('/workflows', '/workflows'), 'none')
  assert.equal(asked, 0)
  assert.equal(departure('/workflows', '/'), 'stay')
  answer = true
  assert.equal(departure('/workflows', '/'), 'leave')
  assert.equal(asked, 2)
  release()
})
