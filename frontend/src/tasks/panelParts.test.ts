import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  blockersSummary,
  BODY_LINES,
  bodyIsCut,
  changedText,
  childTasksOpenAtFirst,
  countSummary,
  detailsOpened,
  parentSummary,
  saveThenUpload,
  splitChildren,
  TIMELINE_LINES,
} from './panelParts.ts'

type Column = 'now' | 'next' | 'later' | 'done'
const child = (id: number, column: Column) => ({
  id,
  number: id,
  title: `Child ${id}`,
  column,
  latest_run_state: null,
})
const blocker = (id: number) => ({ id, number: id, title: `Task ${id}`, column: 'later' as const, wontfix: false, in_intake: false })

test('a Body is cut to 8 lines only when that hides three lines or more', () => {
  assert.equal(bodyIsCut(3 * 24, 24, BODY_LINES), false)
  assert.equal(bodyIsCut(8 * 24, 24, BODY_LINES), false)
  assert.equal(bodyIsCut(10 * 24, 24, BODY_LINES), false)
  assert.equal(bodyIsCut(11 * 24, 24, BODY_LINES), true)
  assert.equal(bodyIsCut(11 * 24 - 0.4, 24, BODY_LINES), true)
  assert.equal(bodyIsCut(400 * 24, 24, BODY_LINES), true)
})

test('a Note or Comment is cut to 5 lines from 8 lines on', () => {
  assert.equal(TIMELINE_LINES, 5)
  assert.equal(bodyIsCut(1 * 24, 24, TIMELINE_LINES), false)
  assert.equal(bodyIsCut(5 * 24, 24, TIMELINE_LINES), false)
  assert.equal(bodyIsCut(7 * 24, 24, TIMELINE_LINES), false)
  assert.equal(bodyIsCut(8 * 24, 24, TIMELINE_LINES), true)
  assert.equal(bodyIsCut(8 * 24 - 0.4, 24, TIMELINE_LINES), true)
  assert.equal(bodyIsCut(8000 * 24, 24, TIMELINE_LINES), true)
})

test('a <details> counts as opened by the reader only if it was seen closed', () => {
  const first = { open: false }
  const second = { open: false }
  const closed = new Set([first, second])
  assert.equal(detailsOpened(closed, [first, second]), false) // the text grew by itself: a diagram
  second.open = true
  assert.equal(detailsOpened(closed, [first, second]), true)
  assert.equal(detailsOpened(new Set([first]), [first, second]), false) // open since before
  assert.equal(detailsOpened(new Set<{ open: boolean }>(), [{ open: true }]), false) // written as open
  assert.equal(detailsOpened(new Set<{ open: boolean }>(), []), false)
})

test('done Child Tasks are kept apart, and the Blocked ones come after the others', () => {
  const { unfinished, done } = splitChildren({
    children: [child(1, 'done'), child(2, 'later'), child(3, 'now'), child(4, 'done'), child(5, 'later')],
    blocked_child_ids: [2],
  })
  assert.deepEqual(unfinished.map((c) => c.id), [3, 5, 2])
  assert.deepEqual(done.map((c) => c.id), [1, 4])
})

test('the Child Tasks are folded at first only when all are done', () => {
  assert.equal(childTasksOpenAtFirst({ children: [child(1, 'done'), child(2, 'later')] }), true)
  assert.equal(childTasksOpenAtFirst({ children: [child(1, 'done'), child(2, 'done')] }), false)
  assert.equal(childTasksOpenAtFirst({ children: [] }), true)
})

test('a folded row says what is in it', () => {
  assert.equal(parentSummary({ parent_id: 40, parent_number: 40, parent_title: 'The spec' }), 'T-40 The spec')
  assert.equal(parentSummary({ parent_id: 40, parent_number: 40, parent_title: null }), 'T-40')
  assert.equal(parentSummary({ parent_id: null, parent_number: null, parent_title: null }), 'None')
  assert.equal(countSummary(3), '3')
  assert.equal(countSummary(0), 'None')
  assert.equal(blockersSummary({ blocked_by: [blocker(1), blocker(2)], blocks: [] }), '2')
  assert.equal(blockersSummary({ blocked_by: [], blocks: [] }), 'None')
  assert.equal(
    blockersSummary({ blocked_by: [], blocks: [blocker(1), blocker(2), blocker(3)] }),
    'None · blocks 3',
  )
})

test('an edit sends only what was changed, a blank Body as none', () => {
  const from = { title: 'Title', body: 'Body' }
  assert.equal(changedText(from, { ...from }), null)
  assert.deepEqual(changedText(from, { title: 'New', body: 'Body' }), { title: 'New' })
  assert.deepEqual(changedText(from, { title: 'Title', body: 'New' }), {
    body: 'New',
    body_from: 'Body',
  })
  assert.deepEqual(changedText(from, { title: 'New', body: ' \n' }), {
    title: 'New',
    body: null,
    body_from: 'Body',
  })
  assert.equal(changedText({ title: 'Title', body: '' }, { title: 'Title', body: '  ' }), null)
})

test('an edit is saved before the files are uploaded, whose paths follow the saved Body', () => {
  const done: string[] = []
  let saved = () => {}
  saveThenUpload(
    { body: 'new' },
    (changes, then) => {
      done.push(`save ${changes.body}`)
      saved = then
    },
    () => done.push('upload'),
  )
  assert.deepEqual(done, ['save new']) // nothing is uploaded until the save has succeeded
  saved()
  assert.deepEqual(done, ['save new', 'upload'])
})

test('an edit with no change to the text only uploads the files', () => {
  const done: string[] = []
  saveThenUpload(
    null,
    () => done.push('save'),
    () => done.push('upload'),
  )
  assert.deepEqual(done, ['upload'])
})
