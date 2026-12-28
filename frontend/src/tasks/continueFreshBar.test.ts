import assert from 'node:assert/strict'
import test from 'node:test'
import { continueFreshBar, type BarSession } from './continueFreshBar.ts'

const AT_70 = { shown: true, percentage: 70 }

function session(
  context: number | null,
  progress: unknown = null,
  refusal: string | null = null,
): BarSession {
  return {
    usage: { context_percentage: context },
    continue_fresh: {
      available: refusal === null,
      refusal: refusal === null ? null : { code: refusal, message: 'No.' },
      progress,
    },
  } as BarSession
}

const stopped = (code: string) => ({ state: 'stopped', reason: { code, message: 'x' } })

test('it offers at or above the percentage, and not below it', () => {
  assert.deepEqual(continueFreshBar(session(69), AT_70), { full: false, shown: false })
  assert.deepEqual(continueFreshBar(session(70), AT_70), { full: true, shown: true })
  assert.deepEqual(continueFreshBar(session(100), AT_70), { full: true, shown: true })
  assert.equal(continueFreshBar(session(1), { shown: true, percentage: 1 }).full, true)
  assert.equal(continueFreshBar(session(99), { shown: true, percentage: 100 }).full, false)
})

test('unknown Context, no Session or an unread setting offer nothing', () => {
  assert.equal(continueFreshBar(session(null), AT_70).shown, false)
  assert.equal(continueFreshBar({ ...session(90), usage: null }, AT_70).shown, false)
  assert.equal(continueFreshBar(undefined, AT_70).shown, false)
  assert.equal(continueFreshBar(session(90), undefined).shown, false)
})

test('switched off, neither the amber nor the button shows', () => {
  assert.deepEqual(continueFreshBar(session(90), { shown: false, percentage: 70 }), {
    full: false,
    shown: false,
  })
})

test('it offers while it cannot be pressed, to say why', () => {
  assert.equal(continueFreshBar(session(90, null, 'mid_turn'), AT_70).shown, true)
  assert.equal(continueFreshBar(session(90, null, 'needs_input'), AT_70).shown, true)
})

test('an Agent that does not support it never has either', () => {
  const codex = session(95, stopped('turn_ended'), 'agent_unsupported')

  assert.deepEqual(continueFreshBar(codex, AT_70), { full: false, shown: false })
})

test('one under way or failed shows whatever the threshold and the switch', () => {
  const off = { shown: false, percentage: 70 }
  for (const progress of [
    { state: 'writing_handoff', reason: null },
    { state: 'ending_turn', reason: null },
    { state: 'clearing', reason: null },
    { state: 'sending_note', reason: null },
    { state: 'note_not_sent', reason: null },
    stopped('not_a_handoff'),
    stopped('other_prompt'),
  ]) {
    assert.deepEqual(continueFreshBar(session(3, progress), off), { full: false, shown: true })
    assert.equal(continueFreshBar(session(null, progress), undefined).shown, true)
  }
})

test('one you cancelled, or that ended well, needs nothing from you', () => {
  for (const progress of [
    stopped('cancelled'),
    { state: 'done', reason: null },
  ]) {
    assert.equal(continueFreshBar(session(3, progress), AT_70).shown, false)
  }
})
