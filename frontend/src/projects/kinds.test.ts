import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  addKind,
  canMoveKind,
  draftsFromKinds,
  editKind,
  kindsBody,
  kindsChanged,
  moveKind,
  removeKind,
} from './kinds.ts'
import { entryNames } from './namedDrafts.ts'

const saved = [
  { name: 'technical', description: 'Code', built_in: true },
  { name: 'human', description: 'Yours', built_in: true },
  { name: 'design', description: 'Looks', built_in: false },
  { name: 'docs', description: 'Words', built_in: false },
]
const names = (drafts: { name: string }[]) => drafts.map((kind) => kind.name)

describe('Kinds of a Project', () => {
  it('is unchanged until something is edited, and sends no built_in', () => {
    assert.equal(kindsChanged(draftsFromKinds(saved), saved), false)
    const edited = editKind(draftsFromKinds(saved), 2, { description: 'Layout' })
    assert.equal(kindsChanged(edited, saved), true)
    assert.deepEqual(kindsBody(edited)[2], { name: 'design', description: 'Layout' })
  })

  it('adds a Kind at the end with a free name', () => {
    const once = addKind(draftsFromKinds(saved))
    assert.equal(names(once).at(-1), 'new-kind')
    assert.equal(names(addKind(once)).at(-1), 'new-kind-2')
  })

  it('gives a Track the names as they will be saved: lowercase, and none still empty', () => {
    const typed = editKind(addKind(draftsFromKinds(saved)), 4, { name: ' Fancy ' })
    assert.deepEqual(entryNames(typed), ['technical', 'human', 'design', 'docs', 'fancy'])
    assert.equal(kindsBody(typed)[4].name, 'fancy')
    assert.equal(entryNames(editKind(typed, 4, { name: ' ' })).length, 4)
  })

  it('changes only the description of a built-in Kind', () => {
    const edited = editKind(draftsFromKinds(saved), 0, { name: 'other', description: 'New' })
    assert.deepEqual(kindsBody(edited)[0], { name: 'technical', description: 'New' })
  })

  it('removes an added Kind but not a built-in one', () => {
    const drafts = draftsFromKinds(saved)
    assert.deepEqual(names(removeKind(drafts, 2)), ['technical', 'human', 'docs'])
    assert.deepEqual(names(removeKind(drafts, 0)), names(drafts))
  })

  it('reorders the added Kinds, and leaves the built-in ones first', () => {
    const drafts = draftsFromKinds(saved)
    assert.deepEqual(names(moveKind(drafts, 3, -1)), ['technical', 'human', 'docs', 'design'])
    assert.equal(canMoveKind(drafts, 2, -1), false)
    assert.equal(canMoveKind(drafts, 0, 1), false)
    assert.equal(canMoveKind(drafts, 1, 1), false)
    assert.equal(canMoveKind(drafts, 1, -1), false)
    assert.equal(canMoveKind(drafts, 3, 1), false)
    assert.equal(canMoveKind(drafts, 2, 1), true)
  })
})
