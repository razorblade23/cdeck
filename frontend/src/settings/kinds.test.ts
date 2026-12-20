import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { canRemoveKind, kindAddBody, kindDescription } from './kinds.ts'

describe('the Kinds list', () => {
  it('builds the body of an added Kind, trimmed', () => {
    assert.deepEqual(kindAddBody({ name: ' design ', description: ' UI work ' }), {
      name: 'design',
      description: 'UI work',
    })
  })

  it('refuses a Kind with no name or no description before sending it', () => {
    assert.equal(typeof kindAddBody({ name: '', description: 'x' }), 'string')
    assert.equal(typeof kindAddBody({ name: 'x', description: '  ' }), 'string')
  })

  it('refuses an empty description when editing one', () => {
    assert.deepEqual(kindDescription(' New '), { description: 'New' })
    assert.equal(typeof kindDescription(''), 'string')
  })

  it('removes only a Kind that is not built in', () => {
    assert.equal(canRemoveKind({ built_in: true }), false)
    assert.equal(canRemoveKind({ built_in: false }), true)
  })
})
