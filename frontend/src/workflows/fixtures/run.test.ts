import assert from 'node:assert/strict'
import { test } from 'node:test'
import { aRun, aStep, anAttempt } from './run.ts'

test('aRun is a running Run with no Steps unless told otherwise', () => {
  const run = aRun()
  assert.equal(run.state, 'running')
  assert.deepEqual(run.steps, [])
  assert.equal(run.retry.offered, false)
})

test('aRun takes shallow overrides', () => {
  const step = aStep()
  const run = aRun({ state: 'failed', steps: [step] })
  assert.equal(run.state, 'failed')
  assert.deepEqual(run.steps, [step])
  assert.equal(run.id, aRun().id)
})

test('aStep is a running Step with no Attempts, and an override wins', () => {
  assert.equal(aStep().state, 'running')
  assert.deepEqual(aStep().attempts, [])
  assert.equal(aStep({ key: 'build', state: 'done' }).key, 'build')
  assert.equal(aStep({ state: 'done' }).state, 'done')
})

test('anAttempt is a running Attempt, and an override wins', () => {
  assert.equal(anAttempt().state, 'running')
  assert.equal(anAttempt().finished_at, null)
  assert.equal(anAttempt({ number: 2 }).number, 2)
})

test('each call returns fresh values', () => {
  assert.notEqual(aRun().steps, aRun().steps)
  assert.notEqual(aStep().attempts, aStep().attempts)
})
