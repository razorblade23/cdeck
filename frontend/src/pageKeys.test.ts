import assert from 'node:assert/strict'
import { test } from 'node:test'
import { isPageKey } from './pageKeys.ts'

type Down = { repeat?: boolean; over?: boolean }

/** Which of the keydowns, in order, are the page's. */
function forPage(...downs: Down[]): boolean[] {
  let was = false
  return downs.map(({ repeat = false, over = false }) => (was = isPageKey(repeat, over, was)))
}

const held = { repeat: true }

test('a press with nothing over the page is the page’s, and so are its repeats', () => {
  assert.deepEqual(forPage({}, held, held), [true, true, true])
})

test('a press over the page is not the page’s', () => {
  assert.deepEqual(forPage({ over: true }, {}, { over: true }), [false, true, false])
})

test('a key held down as what is over the page closes stays with it, until pressed again', () => {
  assert.deepEqual(forPage({ over: true }, held, held, {}, held), [false, false, false, true, true])
})

test('a held key stops acting once something opens over the page, also after that closes', () => {
  assert.deepEqual(forPage({}, { repeat: true, over: true }, held), [true, false, false])
})

test('a repeat whose first press was not seen is not the page’s', () => {
  assert.deepEqual(forPage(held), [false])
})
