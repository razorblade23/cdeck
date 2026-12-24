import assert from 'node:assert/strict'
import { test } from 'node:test'
import { doneRange } from './doneRange.ts'

const last = { showsAll: false, loading: false }
const all = { showsAll: true, loading: false }

test('the line says how many of Done show, and offers all of it', () => {
  assert.deepEqual(doneRange(3, 5, last), { words: 'Last 3 of 5', button: 'Show all' })
})

test('with all of Done shown, the line offers the last ones again', () => {
  assert.deepEqual(doneRange(3, 5, all), { words: 'All 5', button: 'Show last 3' })
})

test('while all of Done loads, the last ones are still what shows', () => {
  assert.deepEqual(doneRange(3, 5, { showsAll: false, loading: true }), {
    words: 'Last 3 of 5',
    button: 'Loading…',
  })
})

test('there is no line when Done holds no more than the limit', () => {
  assert.equal(doneRange(3, 3, last), null)
  assert.equal(doneRange(3, 2, all), null)
})
