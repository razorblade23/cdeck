import assert from 'node:assert/strict'
import { test } from 'node:test'
import { continueFreshView, type ContinueFreshOf } from './continueFresh.ts'

type State = ContinueFreshOf['continue_fresh']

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
): State['progress'] => ({ state: 'stopped', reason: { code, message }, note_id: null })

test('a Task without a live Session shows nothing', () => {
  assert.equal(continueFreshView(undefined, false), null)
})

test('a Session that can be pressed has the button alone, which says nothing of clearing', () => {
  assert.deepEqual(continueFreshView(session({}), false), {
    button: { label: 'Write a Continuation Note', disabled: false, why: null },
    cancel: false,
    outcome: null,
  })
})

test('a Session of an Agent that does not support it shows nothing', () => {
  const refusal = { code: 'agent_unsupported', message: 'Not with Codex yet.' } as const
  assert.equal(continueFreshView(session({ available: false, refusal }), false), null)
})

test('where it cannot be pressed, the button is disabled with the reason', () => {
  const view = continueFreshView(session({ available: false, refusal: midTurn }), false)
  assert.deepEqual(view?.button, {
    label: 'Write a Continuation Note',
    disabled: true,
    why: 'Wait until Claude Code has ended its turn.',
  })
})

test('while the handoff is written the button says so, with Cancel', () => {
  const view = continueFreshView(
    session({
      available: false,
      refusal: { code: 'under_way', message: 'Claude Code is writing the handoff already.' },
      progress: { state: 'writing_handoff', reason: null, note_id: null },
    }),
    true,
  )
  assert.deepEqual(view, {
    button: { label: 'Writing the handoff…', disabled: true, why: null },
    cancel: true,
    outcome: null,
  })
})

test('a saved Note is said quietly, and it can be pressed again', () => {
  const view = continueFreshView(
    session({ progress: { state: 'note_saved', reason: null, note_id: 7 } }),
    true,
  )
  assert.deepEqual(view?.outcome, { text: 'Continuation Note saved.', failed: false })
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

test('a Session that ended while the handoff was written says so, without a button', () => {
  assert.deepEqual(continueFreshView(undefined, true), {
    button: null,
    cancel: false,
    outcome: { text: 'The Session ended while the handoff was being written.', failed: true },
  })
})
