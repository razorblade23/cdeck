import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  answerReply,
  askingDock,
  carryOnReply,
  carryOnWarning,
  recommendedBlocked,
  recommendedReply,
  refusedReply,
} from './askingDock.ts'

const askingRun = {
  state: 'asking',
  asking: {
    step_key: 'triage',
    attempt_id: 4,
    questions: 'What version?\nWhich system?',
    carry_on_fails: false,
  },
}

test('an Asking Run pins its questions with their line breaks, and no other Run does', () => {
  assert.deepEqual(askingDock(askingRun), {
    stepKey: 'triage',
    attemptId: 4,
    questions: 'What version?\nWhich system?',
    carryOnFails: false,
  })
  assert.equal(askingDock({ state: 'running', asking: null }), null)
  assert.equal(askingDock({ state: 'asking', asking: null }), null)
  assert.equal(askingDock({ state: 'completed', asking: askingRun.asking }), null)
})

test('an Answer to questions names their round, and there is none to send while empty', () => {
  const dock = askingDock(askingRun)!
  assert.deepEqual(answerReply(dock, '  Version 2.\nLinux. '), {
    attempt_id: 4,
    choice: 'answer',
    text: 'Version 2.\nLinux.',
  })
  assert.equal(answerReply(dock, ''), null)
  assert.equal(answerReply(dock, '  \n '), null)
})

test('Go with recommended names the round, with whatever was typed and no need for any', () => {
  const dock = askingDock(askingRun)!
  assert.deepEqual(recommendedReply(dock, ''), { attempt_id: 4, choice: 'recommended' })
  assert.deepEqual(recommendedReply(dock, '  \n '), { attempt_id: 4, choice: 'recommended' })
  assert.deepEqual(recommendedReply(dock, ' Not on Windows. '), {
    attempt_id: 4,
    choice: 'recommended',
    text: 'Not on Windows.',
  })
})

test('Go with recommended takes less text than an Answer, as the phrase counts too', () => {
  const dock = askingDock(askingRun)!
  const room = 10_000 - 'Go with recommended\n\n'.length
  assert.notEqual(recommendedReply(dock, 'a'.repeat(room)), null)
  assert.equal(recommendedReply(dock, 'a'.repeat(room + 1)), null)
})

test('a disabled Go with recommended says why, and only when it is the length', () => {
  const room = 10_000 - 'Go with recommended\n\n'.length
  assert.equal(recommendedBlocked(askingDock(askingRun)!, ''), null)
  assert.equal(recommendedBlocked(askingDock(askingRun)!, 'a'.repeat(room)), null)
  assert.equal(
    recommendedBlocked(askingDock(askingRun)!, 'a'.repeat(room + 1)),
    `To go with recommended, your text can be at most ${room.toLocaleString('en-US')} characters, as the phrase counts too.`,
  )
})

const refusal = { message: 'These questions have been dealt with.' }

test('there is no refusal to show while no reply was refused', () => {
  assert.equal(refusedReply(askingDock(askingRun), { error: null }, {}), null)
  assert.equal(refusedReply(null, { error: null, variables: { attempt_id: 4 } }, {}), null)
})

test('a refused reply whose round is still on screen leaves the text in its box', () => {
  const reply = { error: refusal, variables: { attempt_id: 4 } }
  assert.deepEqual(refusedReply(askingDock(askingRun), reply, { 4: 'Version 2.' }), {
    message: refusal.message,
    kept: null,
  })
})

test('a refused reply keeps what was typed once its round is gone from the screen', () => {
  const reply = { error: refusal, variables: { attempt_id: 3 } }
  const kept = { message: refusal.message, kept: 'Version 2.' }
  // The Run is no longer Asking, or is Asking new questions.
  assert.deepEqual(refusedReply(null, reply, { 3: 'Version 2.' }), kept)
  assert.deepEqual(refusedReply(askingDock(askingRun), reply, { 3: 'Version 2.' }), kept)
  assert.deepEqual(refusedReply(null, reply, { 3: '  ' }), { message: refusal.message, kept: null })
  assert.deepEqual(refusedReply(null, reply, {}), { message: refusal.message, kept: null })
})

test('carrying on without answering names the round and sends no text', () => {
  assert.deepEqual(carryOnReply(askingDock(askingRun)!), { attempt_id: 4, choice: 'carry_on' })
})

test('the page says at the button that carrying on fails a Combine step, and only there', () => {
  const combining = { ...askingRun, asking: { ...askingRun.asking, carry_on_fails: true } }
  assert.match(carryOnWarning(askingDock(combining)!) ?? '', /fails this step.*branch goes back/)
  assert.equal(carryOnWarning(askingDock(askingRun)!), null)
})
