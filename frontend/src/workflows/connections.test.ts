import assert from 'node:assert/strict'
import { test } from 'node:test'
import { connectionsOf } from './connections.ts'

const reads = { plan: [], build: ['plan'], tell: ['plan', 'build'], loop: ['loop', 'tell'] }
const usedBy = { plan: ['build', 'tell'], build: ['tell'], tell: ['loop'], loop: ['loop'] }

test('nothing is marked while no Step is open', () => {
  assert.deepEqual(connectionsOf(null, reads, usedBy), {})
})

test('the Steps the open one reads are told from those that read it', () => {
  assert.deepEqual(connectionsOf('build', reads, usedBy), { plan: ['feeds'], tell: ['reads'] })
})

test('a Step on both ends carries both marks, and the open Step is never marked', () => {
  assert.deepEqual(connectionsOf('tell', reads, usedBy), {
    plan: ['feeds'],
    build: ['feeds'],
    loop: ['reads'],
  })
  assert.deepEqual(connectionsOf('loop', reads, usedBy), { tell: ['feeds'] })
  const both = connectionsOf('x', { x: ['y'] }, { x: ['y'] })
  assert.deepEqual(both, { y: ['feeds', 'reads'] })
})

test('a Step the check did not know of has no marks', () => {
  assert.deepEqual(connectionsOf('new', reads, usedBy), {})
})
