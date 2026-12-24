import assert from 'node:assert/strict'
import { test } from 'node:test'
import { claimHolder, claimLine } from './claims.ts'

test('claimHolder names the Task whose Session holds the Claim', () => {
  assert.equal(claimHolder({ holder_task_id: 5, holder_title: 'Fix login' }), 'T-5 Fix login')
})

test('claimHolder names only the number once that Task is gone', () => {
  assert.equal(claimHolder({ holder_task_id: 5, holder_title: null }), 'T-5')
})

test('claimLine says whose Claim it is', () => {
  assert.equal(
    claimLine({ claim: { holder_task_id: 5, holder_task_number: 5, holder_title: 'Fix login' } }),
    'Claimed by the Session on T-5 Fix login',
  )
})

test('claimLine says nothing for a Task without a Claim', () => {
  assert.equal(claimLine({ claim: null }), null)
})
