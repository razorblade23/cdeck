import assert from 'node:assert/strict'
import { test } from 'node:test'
import { hasLabel, labelOriginText } from './labels.ts'

test('a Label says whether you or an Agent set it', () => {
  const at = '2026-01-02T03:04:05Z'
  assert.match(labelOriginText({ origin: 'user', created_at: at }, 'en-US'), /^You set it, /)
  assert.match(labelOriginText({ origin: 'agent', created_at: at }, 'en-US'), /^An Agent set it, /)
  assert.match(labelOriginText({ origin: 'copied', created_at: at }, 'en-US'), /^Copied from/)
})

test('Labels are told apart without regard to case', () => {
  assert.equal(hasLabel([{ name: 'Bug' }], ' bug '), true)
  assert.equal(hasLabel([{ name: 'Bug' }], 'bugs'), false)
})
