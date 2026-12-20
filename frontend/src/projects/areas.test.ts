import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  addArea,
  areasBody,
  areasChanged,
  canMoveArea,
  draftsFromAreas,
  editArea,
  moveArea,
  removeArea,
} from './areas.ts'

const saved = [
  { name: 'finance', description: 'Money' },
  { name: 'docs', description: 'Words' },
]

describe('Areas of a Project', () => {
  it('is unchanged until something is edited', () => {
    assert.equal(areasChanged(draftsFromAreas(saved), saved), false)
    const edited = editArea(draftsFromAreas(saved), 1, {
      description: 'Prose',
    })
    assert.equal(areasChanged(edited, saved), true)
    assert.deepEqual(areasBody(edited)[1], {
      name: 'docs',
      description: 'Prose',
    })
  })

  it('adds an Area at the end with a free name', () => {
    const once = addArea(draftsFromAreas(saved))
    assert.deepEqual(
      once.map((a) => a.name),
      ['finance', 'docs', 'new-area'],
    )
    assert.ok(
      addArea(once)
        .map((a) => a.name)
        .includes('new-area-2'),
    )
  })

  it('removes an Area', () => {
    assert.deepEqual(
      removeArea(draftsFromAreas(saved), 0).map((a) => a.name),
      ['docs'],
    )
  })

  it('reorders, and stops at both ends', () => {
    const drafts = draftsFromAreas(saved)
    assert.deepEqual(
      moveArea(drafts, 1, -1).map((a) => a.name),
      ['docs', 'finance'],
    )
    assert.equal(moveArea(drafts, 0, -1), drafts)
    assert.equal(canMoveArea(drafts, 1, 1), false)
    assert.equal(canMoveArea(drafts, 0, 1), true)
    assert.equal(areasChanged(moveArea(drafts, 1, -1), saved), true)
  })

  it('trims what it sends', () => {
    assert.deepEqual(areasBody([{ key: 0, name: ' a ', description: ' b ' }]), [
      { name: 'a', description: 'b' },
    ])
  })
})
