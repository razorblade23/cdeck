import assert from 'node:assert/strict'
import test from 'node:test'
import { contextMark, type ContextMarkOf } from './contextMark.ts'

const AT_70 = { shown: true, percentage: 70 }

function session(
  context: number | null,
  state: string | null = null,
  refusal: string | null = null,
): ContextMarkOf {
  return {
    task_id: 7,
    usage: { context_percentage: context },
    continue_fresh: {
      available: refusal === null,
      refusal: refusal === null ? null : { code: refusal, message: 'No.' },
      progress: state === null ? null : { state, reason: null },
    },
  } as ContextMarkOf
}

test('known Context reads Ctx, and Context to assistive technology', () => {
  assert.deepEqual(contextMark(session(42), AT_70), {
    text: 'Ctx 42%',
    spoken: 'Context 42%',
    full: false,
  })
})

test('0 is a known value', () => {
  assert.equal(contextMark(session(0), AT_70)?.text, 'Ctx 0%')
})

test('unknown Context or no Session show nothing', () => {
  assert.equal(contextMark(session(null), AT_70), null)
  assert.equal(contextMark({ ...session(42), usage: null }, AT_70), null)
  const missing = { ...session(42), usage: undefined } as unknown as ContextMarkOf
  assert.equal(contextMark(missing, AT_70), null)
  assert.equal(contextMark(undefined, AT_70), null)
})

test('it is full at or above the percentage, and not below it', () => {
  assert.equal(contextMark(session(69), AT_70)?.full, false)
  assert.equal(contextMark(session(70), AT_70)?.full, true)
  assert.equal(contextMark(session(85), AT_70)?.full, true)
})

test('with the offer off or not yet read it shows, and is never full', () => {
  for (const setting of [{ shown: false, percentage: 70 }, undefined]) {
    assert.deepEqual(contextMark(session(90), setting), {
      text: 'Ctx 90%',
      spoken: 'Context 90%',
      full: false,
    })
  }
})

test('an Agent without Continue fresh shows its Context, never full', () => {
  assert.deepEqual(contextMark(session(95, null, 'agent_unsupported'), AT_70), {
    text: 'Ctx 95%',
    spoken: 'Context 95%',
    full: false,
  })
  assert.equal(contextMark(session(null, null, 'agent_unsupported'), AT_70), null)
})

test('it stays while Continue fresh cannot be pressed, is under way or has a Note to send', () => {
  for (const of of [
    session(85, null, 'mid_turn'),
    session(85, 'writing_handoff'),
    session(85, 'note_not_sent'),
  ]) {
    assert.deepEqual(contextMark(of, AT_70), { text: 'Ctx 85%', spoken: 'Context 85%', full: true })
  }
})
