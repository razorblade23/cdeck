import assert from 'node:assert/strict'
import { test } from 'node:test'
import { continueFreshView, type ContinueFreshOf } from './continueFresh.ts'

type State = ContinueFreshOf['continue_fresh']
const pressed_at = '2027-01-01T10:00:00Z'

const session = (state: Partial<State>): ContinueFreshOf => ({
  continue_fresh: { available: true, refusal: null, progress: null, ...state },
})

const midTurn: State['refusal'] = {
  code: 'mid_turn',
  message: 'Wait until Claude Code has ended its turn.',
}

const stopped = (
  code: NonNullable<NonNullable<State['progress']>['reason']>['code'],
  message: string,
): State['progress'] => ({ state: 'stopped', reason: { code, message }, note_id: null, can_cancel: false, pressed_at })

test('a Task without a live Session shows nothing', () => {
  assert.equal(continueFreshView(undefined, false), null)
})

const nothing = { button: null, cancel: false, busy: false, send: null, outcome: null }

test('a Session that can be pressed has the button alone', () => {
  assert.deepEqual(continueFreshView(session({}), false), {
    ...nothing,
    button: { label: 'Continue fresh', disabled: false, why: null },
  })
})

test('a Session of an Agent that does not support it shows nothing', () => {
  const refusal = { code: 'agent_unsupported', message: 'Not with Codex yet.' } as const
  assert.equal(continueFreshView(session({ available: false, refusal }), false), null)
})

test('where it cannot be pressed, the button is disabled with the reason', () => {
  const view = continueFreshView(session({ available: false, refusal: midTurn }), false)
  assert.deepEqual(view?.button, {
    label: 'Continue fresh',
    disabled: true,
    why: 'Wait until Claude Code has ended its turn.',
  })
})

test('while the handoff is written the button says so, with Cancel', () => {
  const view = continueFreshView(
    session({
      available: false,
      refusal: { code: 'under_way', message: 'Claude Code is writing the handoff already.' },
      progress: { state: 'writing_handoff', reason: null, note_id: null, can_cancel: true, pressed_at },
    }),
    true,
  )
  assert.deepEqual(view, {
    ...nothing,
    button: { label: 'Writing the handoff…', disabled: true, why: null },
    cancel: true,
    busy: true,
  })
})

test('while a turn after the handoff goes on the button says so, with Cancel', () => {
  const refusal = { code: 'under_way', message: 'Under way already.' } as const
  const progress = { state: 'ending_turn', reason: null, note_id: 7, can_cancel: true, pressed_at } as const
  const view = continueFreshView(session({ available: false, refusal, progress }), true)
  assert.deepEqual(view, {
    ...nothing,
    button: { label: 'Waiting for the turn to end…', disabled: true, why: null },
    cancel: true,
    busy: true,
  })
})

test('once it clears, the button says what cdeck does, without Cancel', () => {
  const labels = [
    ['clearing', 'Clearing the conversation…'],
    ['sending_note', 'Sending the Note…'],
  ] as const
  for (const [state, label] of labels) {
    const refusal = { code: 'under_way', message: 'Under way already.' } as const
    const progress = { state, reason: null, note_id: 7, can_cancel: false, pressed_at }
    const view = continueFreshView(session({ available: false, refusal, progress }), true)
    assert.deepEqual(view, {
      ...nothing,
      button: { label, disabled: true, why: null },
      busy: true,
    })
  }
})

const notSent: State['progress'] = {
  state: 'note_not_sent',
  reason: { code: 'not_confirmed', message: "The Continuation Note wasn't sent." },
  note_id: 7,
  can_cancel: false,
  pressed_at,
}

test('a Note that was not sent can be sent, in place of Continue fresh', () => {
  const refusal = { code: 'note_not_sent', message: 'Send it first.' } as const
  const view = continueFreshView(
    session({ available: false, refusal, progress: notSent }),
    true,
  )
  assert.deepEqual(view, {
    ...nothing,
    send: { label: 'Send the Continuation Note', disabled: false, why: null },
    outcome: { text: "The Continuation Note wasn't sent.", failed: true },
  })
})

test('a Note is not sent while the Agent is at work, with the reason', () => {
  const view = continueFreshView(
    session({ available: false, refusal: midTurn, progress: notSent }),
    true,
  )
  assert.deepEqual(view?.send, {
    label: 'Send the Continuation Note',
    disabled: true,
    why: midTurn.message,
  })
})

test('one that is done is said quietly, and it can be pressed again', () => {
  const view = continueFreshView(
    session({ progress: { state: 'done', reason: null, note_id: 7, can_cancel: false, pressed_at } }),
    true,
  )
  assert.deepEqual(view?.outcome, {
    text: 'Continued from the Continuation Note.',
    failed: false,
  })
  assert.equal(view?.button?.disabled, false)
})

test('one that stopped shows the reason, beside why it cannot be pressed now', () => {
  const view = continueFreshView(
    session({
      available: false,
      refusal: midTurn,
      progress: stopped('other_prompt', 'Another prompt was sent.'),
    }),
    true,
  )
  assert.deepEqual(view?.outcome, { text: 'Another prompt was sent.', failed: true })
  assert.equal(view?.button?.why, midTurn.message)
})

test('a Cancel is not shown as a failure', () => {
  const view = continueFreshView(
    session({ progress: stopped('cancelled', 'Cancelled, so no Note is saved.') }),
    true,
  )
  assert.deepEqual(view?.outcome, { text: 'Cancelled, so no Note is saved.', failed: false })
})

test('a Session that ended while one was under way says so, without a button', () => {
  assert.deepEqual(continueFreshView(undefined, true), {
    ...nothing,
    outcome: { text: 'The Session ended before Continue fresh was finished.', failed: true },
  })
})
