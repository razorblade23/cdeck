import assert from 'node:assert/strict'
import test from 'node:test'
import { continueFreshView, type ContinueFreshView } from './continueFresh.ts'
import { continueFreshBar, continueFreshIcon, isSecondTap, type BarSession } from './continueFreshBar.ts'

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

const view = (progress: unknown, refusal: string | null = null) =>
  continueFreshView(session(80, progress, refusal), false) as ContinueFreshView

const idle = { full: false, pressing: false, cancelling: false }

const underWay = (state: string, can_cancel: boolean) =>
  view({ state, reason: null, can_cancel }, 'under_way')

test('offered, the icon is Continue fresh, and says that Context is getting full', () => {
  const offered = {
    icon: 'note',
    label: 'Continue fresh',
    detail: null,
    disabled: false,
    press: 'continue',
  }
  assert.deepEqual(continueFreshIcon(view(null), idle), offered)
  assert.deepEqual(continueFreshIcon(view(null), { ...idle, full: true }), {
    ...offered,
    detail: 'Context is getting full',
  })
})

test('offered but not to be pressed, it is dimmed with the reason, or while the press is sent', () => {
  const refused = continueFreshIcon(view(null, 'mid_turn'), { ...idle, full: true })
  assert.equal(refused?.disabled, true)
  assert.equal(refused?.detail, 'No.')
  assert.equal(continueFreshIcon(view(null), { ...idle, pressing: true })?.disabled, true)
})

test('under way, while it can be cancelled, the icon cancels', () => {
  for (const state of ['writing_handoff', 'ending_turn']) {
    assert.deepEqual(continueFreshIcon(underWay(state, true), { ...idle, full: true }), {
      icon: 'close',
      label: 'Cancel Continue fresh',
      detail: null,
      disabled: false,
      press: 'cancel',
    })
  }
})

test('while the cancel is sent, the icon is dimmed and says so', () => {
  const icon = continueFreshIcon(underWay('writing_handoff', true), { ...idle, cancelling: true })
  assert.equal(icon?.icon, 'close')
  assert.equal(icon?.label, 'Cancelling…')
  assert.equal(icon?.disabled, true)
})

test('too late to cancel, the icon is a dimmed note whose tooltip says what goes on', () => {
  for (const [state, words] of [
    ['writing_handoff', 'Writing the handoff…'],
    ['ending_turn', 'Waiting for the turn to end…'],
    ['clearing', 'Clearing the conversation…'],
    ['sending_note', 'Sending the Note…'],
  ]) {
    assert.deepEqual(continueFreshIcon(underWay(state, false), idle), {
      icon: 'note',
      label: 'Continue fresh',
      detail: words,
      disabled: true,
      press: null,
    })
  }
})

test('with a Note that was not sent, there is no icon', () => {
  const notSent = view({ state: 'note_not_sent', reason: { code: 'no_prompt', message: 'x' } })
  assert.equal(continueFreshIcon(notSent, idle), null)
})

test('the second tap of a double tap is one, a later press is not', () => {
  assert.equal(isSecondTap(undefined, 100), false)
  assert.equal(isSecondTap(1000, 1050), true)
  assert.equal(isSecondTap(1000, 1400), true)
  assert.equal(isSecondTap(1000, 1600), false)
})
