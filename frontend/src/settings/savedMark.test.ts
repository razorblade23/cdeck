import assert from 'node:assert/strict'
import { test } from 'node:test'

import { changeSaved, changeStarted, markCleared, markSentence, NO_MARK } from './savedMark.ts'

const AGENT = { id: 'default-agent', name: 'Default Agent' }
const SWITCH = { id: 'step-memory', name: 'Limit the memory of each step' }

test('a change shows the mark at its control once it is saved, and names it', () => {
  const started = changeStarted(NO_MARK)
  assert.equal(started.at, null)
  assert.equal(markSentence(started), '')
  const saved = changeSaved(started, started.started, AGENT)
  assert.deepEqual(saved.at, AGENT)
  assert.equal(markSentence(saved), 'Saved: Default Agent')
})

test('the next change takes the mark away, and one that fails leaves none', () => {
  const first = changeStarted(NO_MARK)
  const next = changeStarted(changeSaved(first, first.started, AGENT))
  assert.equal(next.at, null)
})

test('of two changes that overlap, only the one started last shows it', () => {
  const first = changeStarted(NO_MARK)
  const second = changeStarted(first)
  // The first ends first, or last: either way it shows nothing.
  assert.equal(changeSaved(second, first.started, AGENT).at, null)
  const saved = changeSaved(second, second.started, SWITCH)
  assert.deepEqual(changeSaved(saved, first.started, AGENT).at, SWITCH)
})

test('typing takes the mark away, and a change under way may still show its own', () => {
  const started = changeStarted(NO_MARK)
  const saved = changeSaved(started, started.started, AGENT)
  assert.equal(markCleared(saved).at, null)
  assert.deepEqual(changeSaved(markCleared(started), started.started, AGENT).at, AGENT)
})
