import assert from 'node:assert/strict'
import { test } from 'node:test'
import { isUnfinished, runListLabel, runStateLabel } from './runStates.ts'

test('Run states are named as the glossary does', () => {
  assert.equal(runStateLabel('at_gate'), 'At a Gate')
  assert.equal(runStateLabel('running'), 'Running')
  assert.equal(runStateLabel('at_join'), 'At a Join')
  assert.equal(runStateLabel('asking'), 'Asking')
})

test('a state the backend does not know is shown as it is', () => {
  assert.equal(runStateLabel('whatever'), 'whatever')
})

test('the list calls an Asking Run "Has questions" and any other as the glossary does', () => {
  assert.equal(runListLabel('asking'), 'Has questions')
  assert.equal(runListLabel('at_gate'), 'At a Gate')
})

test('only a Run that has not ended can be Cancelled', () => {
  for (const state of ['queued', 'running', 'at_gate', 'at_join', 'asking']) {
    assert.equal(isUnfinished(state), true)
  }
  for (const state of ['completed', 'failed', 'cancelled']) assert.equal(isUnfinished(state), false)
})
