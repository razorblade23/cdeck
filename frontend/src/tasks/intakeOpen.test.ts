import assert from 'node:assert/strict'
import { test } from 'node:test'
import { onIntakeRequest, openIntake, takeIntakeRequest } from './intakeOpen.ts'

test('a request to open Intake is taken once, by the Board of its Project', () => {
  let asked = 0
  const stop = onIntakeRequest(() => asked++)

  openIntake(7)

  assert.equal(asked, 1)
  assert.equal(takeIntakeRequest(8), false)
  assert.equal(takeIntakeRequest(7), true)
  assert.equal(takeIntakeRequest(7), false)
  stop()
  openIntake(7)
  assert.equal(asked, 1)
  takeIntakeRequest(7)
})

test('a Board that is not there yet finds the request when it is', () => {
  openIntake(3)

  assert.equal(takeIntakeRequest(3), true)
})
