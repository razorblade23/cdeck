import assert from 'node:assert/strict'
import { test } from 'node:test'
import { hasLabel, labelOriginShort, labelOriginText } from './labels.ts'

test('a Label says whether you or an Agent set it', () => {
  const at = '2026-01-02T03:04:05Z'
  assert.match(labelOriginText({ origin: 'user', created_at: at }, 'en-US'), /^You set it, /)
  assert.match(labelOriginText({ origin: 'agent', created_at: at }, 'en-US'), /^An Agent set it, /)
  assert.match(labelOriginText({ origin: 'cdeck', created_at: at }, 'en-US'), /^cdeck set it, /)
  assert.match(labelOriginText({ origin: 'copied', created_at: at }, 'en-US'), /^Copied from/)
})

test('Labels are told apart without regard to case', () => {
  assert.equal(hasLabel([{ name: 'Bug' }], ' bug '), true)
  assert.equal(hasLabel([{ name: 'Bug' }], 'bugs'), false)
})

test('a Label says in a few words who set it, and when', () => {
  const now = new Date('2026-12-15T12:00:00Z')
  const at = '2026-12-02T12:00:00Z'
  assert.equal(labelOriginShort({ origin: 'user', created_at: at }, 'en-US', now), 'You, Dec 2')
  assert.equal(labelOriginShort({ origin: 'agent', created_at: at }, 'en-US', now), 'Agent, Dec 2')
  assert.equal(labelOriginShort({ origin: 'cdeck', created_at: at }, 'en-US', now), 'cdeck, Dec 2')
  assert.equal(labelOriginShort({ origin: 'copied', created_at: at }, 'en-US', now), 'From Issue')
  assert.equal(
    labelOriginShort({ origin: 'user', created_at: '2025-03-04T12:00:00Z' }, 'en-US', now),
    'You, Mar 4, 2025',
  )
})
