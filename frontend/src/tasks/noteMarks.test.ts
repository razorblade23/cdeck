import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Note } from './api.ts'
import { categoryName, isCdecksCategory, OFFERED_CATEGORIES } from './noteCategory.ts'
import { categoryFilters, parseSuperseder, passesFilters, supersededBy } from './noteMarks.ts'

const of = (...categories: Note['category'][]) => categories.map((category) => ({ category }))

test('filters are offered only for two or more Categories, plain Notes not counting', () => {
  assert.deepEqual(categoryFilters(of()), [])
  assert.deepEqual(categoryFilters(of('spec', 'spec')), [])
  assert.deepEqual(categoryFilters(of('spec', null)), [])
  assert.deepEqual(categoryFilters(of('brief', 'spec')), ['spec', 'brief'])
  assert.deepEqual(categoryFilters(of(null, 'carry-over', 'spec')), ['spec', 'carry-over', 'plain'])
})

test('with no filter pressed every Note shows, and else those of the ones pressed', () => {
  assert.ok(passesFilters({ category: null }, []))
  assert.ok(passesFilters({ category: 'spec' }, ['spec', 'brief']))
  assert.ok(passesFilters({ category: null }, ['plain']))
  assert.ok(!passesFilters({ category: null }, ['spec']))
  assert.ok(!passesFilters({ category: 'report' }, ['plain']))
})

test("cdeck's own Categories are not offered", () => {
  assert.deepEqual(OFFERED_CATEGORIES, ['plain', 'spec', 'brief', 'decision', 'research', 'report', 'triage'])
  assert.ok(isCdecksCategory('continuation') && isCdecksCategory('carry-over'))
  assert.equal(categoryName('carry-over'), 'Carry-over')
})

const superseded = (note_id: number | null, task_id: number) => ({
  task_id: 1,
  superseded: {
    note_id,
    task_id,
    task_number: 40 + task_id,
    marked_by: 'user' as const,
    marked_at: '2027-01-01T10:00:00Z',
  },
})

test('what superseded a Note is named, with where its link leads', () => {
  assert.equal(supersededBy({ task_id: 1, superseded: null }), null)
  assert.deepEqual(supersededBy(superseded(245, 1)), { name: 'Note 245', noteId: 245 })
  assert.deepEqual(supersededBy(superseded(null, 2)), { name: 'T-42', taskId: 2 })
  // A Note of another Task is reached by opening that Task.
  assert.deepEqual(supersededBy(superseded(245, 2)), { name: 'Note 245 of T-42', taskId: 2 })
})

test('what supersedes a Note is typed as its number, or a Task as T-99', () => {
  for (const typed of ['245', ' 245 ', 'Note 245', 'note245']) {
    assert.deepEqual(parseSuperseder(typed), { noteId: 245 }, typed)
  }
  for (const typed of ['T-99', 't-99 ']) {
    assert.deepEqual(parseSuperseder(typed), { taskNumber: 99 }, typed)
  }
  for (const typed of ['', 'the new one', '#99', 'T99', '245 246']) {
    assert.equal(parseSuperseder(typed), null, typed)
  }
})
