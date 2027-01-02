import assert from 'node:assert/strict'
import { test } from 'node:test'
import { nextRows, rowToFocus } from './sessionRows.ts'

test('no row is new when the list is first read', () => {
  assert.deepEqual(nextRows(null, [1, 2]), { ids: [1, 2], added: [] })
})

test('a Session that appears later is new, also after an empty list', () => {
  assert.deepEqual(nextRows({ ids: [1, 2], added: [] }, [3, 1, 2]).added, [3])
  assert.deepEqual(nextRows({ ids: [], added: [] }, [3]).added, [3])
})

test('the same list again changes nothing, so a row that is fading in goes on', () => {
  const rows = { ids: [3, 1], added: [3] }
  assert.equal(nextRows(rows, [3, 1]), rows)
})

test('a row that only moves, or stays as another leaves, is not new', () => {
  assert.deepEqual(nextRows({ ids: [3, 1, 2], added: [3] }, [1, 3, 2]).added, [])
  assert.deepEqual(nextRows({ ids: [3, 1, 2], added: [3] }, [3, 2]).added, [])
})

test('the focus of a row that left goes to the next one', () => {
  assert.equal(rowToFocus([1, 2, 3], 2, [1, 3]), 3)
  assert.equal(rowToFocus([1, 2, 3], 1, [3, 2]), 2)
})

test('with no next row it goes to the nearest one before', () => {
  assert.equal(rowToFocus([1, 2, 3], 3, [1, 2]), 2)
  assert.equal(rowToFocus([1, 2, 3], 2, [1, 4]), 1)
})

test('with none of the rows left there is none to focus', () => {
  assert.equal(rowToFocus([1], 1, []), null)
  assert.equal(rowToFocus([1, 2], 1, []), null)
})
