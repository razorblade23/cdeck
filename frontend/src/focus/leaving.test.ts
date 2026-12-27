import assert from 'node:assert/strict'
import { test, type TestContext } from 'node:test'
import { setLeaveGuard } from '../leaveGuard.ts'
import { mayShowTask, mayToggleDetails } from './leaving.ts'

/** A form with something to lose, where the user chooses to stay. Counts the questions. */
function stay(t: TestContext) {
  const asked = { times: 0 }
  t.after(
    setLeaveGuard(() => {
      asked.times++
      return false
    }),
  )
  return asked
}

test('hiding the details asks, and showing them does not', (t) => {
  const asked = stay(t)
  assert.equal(mayToggleDetails(false), true)
  assert.equal(asked.times, 0)
  assert.equal(mayToggleDetails(true), false)
  assert.equal(asked.times, 1)
})

test('switching to another Task asks, and picking the current one does not', (t) => {
  const asked = stay(t)
  assert.equal(mayShowTask(1, 1), true)
  assert.equal(asked.times, 0)
  assert.equal(mayShowTask(2, 1), false)
  assert.equal(asked.times, 1)
})
