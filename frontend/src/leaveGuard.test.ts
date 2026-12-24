import assert from 'node:assert/strict'
import { test } from 'node:test'
import { departure, leaveUnasked, mayLeave, setLeaveGuard } from './leaveGuard.ts'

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

test('everything there is to lose is asked about, until you stay', () => {
  const asked: string[] = []
  const guard = (name: string, answer: boolean) =>
    setLeaveGuard(() => {
      asked.push(name)
      return answer
    })
  const releases = [guard('first', true), guard('second', false), guard('third', true)]
  assert.equal(mayLeave(), false)
  assert.deepEqual(asked, ['first', 'second'])
  for (const release of releases) release()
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

test('leaving once all is saved asks nothing, and only then', () => {
  let asked = 0
  const release = setLeaveGuard(() => {
    asked++
    return false
  })
  leaveUnasked(() => assert.equal(departure('/', '/board'), 'leave'))
  assert.equal(asked, 0)
  assert.throws(() =>
    leaveUnasked(() => {
      throw new Error('failed')
    }),
  )
  assert.equal(mayLeave(), false)
  assert.equal(asked, 1)
  release()
})

test('a guard isn’t asked about a change of address that keeps what it guards', () => {
  let asked = 0
  const release = setLeaveGuard(
    () => {
      asked++
      return false
    },
    (path) => path === '/board',
  )
  assert.equal(departure('/', '/board'), 'leave')
  assert.equal(asked, 0)
  assert.equal(departure('/', '/workflows'), 'stay')
  assert.equal(asked, 1)
  // With no address given, what it guards is leaving the screen all the same.
  assert.equal(mayLeave(), false)
  assert.equal(asked, 2)
  release()
})

test('another guard is still asked where one keeps what it guards', () => {
  const asked: string[] = []
  const kept = setLeaveGuard(
    () => {
      asked.push('kept')
      return true
    },
    () => true,
  )
  const other = setLeaveGuard(() => {
    asked.push('other')
    return false
  })
  assert.equal(departure('/', '/board'), 'stay')
  assert.deepEqual(asked, ['other'])
  kept()
  other()
})
