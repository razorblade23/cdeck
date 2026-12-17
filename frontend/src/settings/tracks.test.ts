import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  APART,
  FIRST,
  grouped,
  pickedTracks,
  placeBody,
  placeHint,
  placeOf,
  placeOptions,
  typedName,
} from './tracks.ts'

const t = (name: string, in_order: boolean, built_in = false) => ({ name, in_order, built_in })
const LISTED = [
  t('trivial', true, true),
  t('small', true, true),
  t('large', true, true),
  t('design', false),
  t('human', false, true),
]

test('a place is apart at first, then before the first Track or after each in the order', () => {
  assert.deepEqual(
    placeOptions(LISTED).map((o) => o.label),
    ['Apart from the size order', 'Before trivial', 'After trivial', 'After small', 'After large'],
  )
})

test('a Track being edited is not offered as its own place', () => {
  const listed = [t('trivial', true, true), t('medium', true), t('large', true, true)]
  assert.deepEqual(
    placeOptions(listed, 'medium').map((o) => o.value),
    [APART, FIRST, 'after:trivial', 'after:large'],
  )
})

test('a Track’s place is read back as the select holds it', () => {
  const listed = [t('tiny', true), t('trivial', true, true), t('medium', true), t('design', false)]
  assert.equal(placeOf(listed, 'tiny'), FIRST)
  assert.equal(placeOf(listed, 'medium'), 'after:trivial')
  assert.equal(placeOf(listed, 'design'), APART)
})

test('a place is sent as in the order or apart, with the Track it follows', () => {
  assert.deepEqual(placeBody(APART), { in_order: false, after: null })
  assert.deepEqual(placeBody(FIRST), { in_order: true, after: null })
  assert.deepEqual(placeBody('after:small'), { in_order: true, after: 'small' })
})

test('the hint says when cdeck asks at a Gate', () => {
  assert.match(placeHint(APART), /to or from it/)
  assert.match(placeHint('after:small'), /up to it, or up from it/)
})

test('a typed name is kept lowercase and without spaces', () => {
  assert.equal(typedName('Design Review'), 'designreview')
})

test('human has no picker, and is shown last of those apart', () => {
  assert.deepEqual(
    pickedTracks(LISTED).map((x) => x.name),
    ['trivial', 'small', 'large', 'design'],
  )
  const { inOrder, apart } = grouped([...LISTED.slice(0, 3), t('human', false, true), t('x', false)])
  assert.deepEqual(inOrder.map((x) => x.name), ['trivial', 'small', 'large'])
  assert.deepEqual(apart.map((x) => x.name), ['x', 'human'])
})
