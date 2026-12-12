import assert from 'node:assert/strict'
import { test } from 'node:test'
import { keySequence, newlineSequence } from './keys.ts'

test('Claude Code’s newline, Escape then Enter, is its two keys joined', () => {
  assert.equal(newlineSequence(['Escape', 'Enter']), '\x1b\r')
})

test('a newline of a single key is that key', () => {
  assert.equal(newlineSequence(['C-j']), '\n')
})

test('a newline made of a key not known is not guessed at', () => {
  assert.equal(newlineSequence(['F13']), undefined)
  assert.equal(newlineSequence([]), undefined)
})

test('the Newline key sends the Agent’s own newline', () => {
  assert.equal(keySequence('newline', false, '\n'), '\n')
  assert.equal(keySequence('tab', false, '\n'), '\t')
})
