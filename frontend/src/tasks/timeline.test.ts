import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Note } from './api.ts'
import {
  mergeTimeline,
  noteAuthor,
  noteByWhom,
  noteUnsaved,
  visibleTimeline,
} from './timeline.ts'

const note = (
  id: number,
  created_at: string,
  author: Note['author'] = 'user',
): Note => ({
  id,
  task_id: 1, task_number: 1,
  author,
  text: `note ${id}`,
  created_at,
  edited_at: null,
  category: null,
  superseded: null,
  supersedes: [],
})
const comment = (text: string, created_at: string) => ({
  author: 'octocat',
  created_at,
  text,
})

test("a Note a Run wrote is cdeck's", () => {
  assert.equal(noteAuthor({ author: 'cdeck' }), 'cdeck')
})

test('Notes and Comments are merged oldest first', () => {
  const merged = mergeTimeline(
    [note(1, '2026-01-02T00:00:00Z'), note(2, '2026-01-04T00:00:00Z')],
    [
      comment('a', '2026-01-01T00:00:00Z'),
      comment('b', '2026-01-03T00:00:00Z'),
    ],
  )
  assert.deepEqual(
    merged.map(
      (e) => e.kind + ':' + (e.kind === 'note' ? e.note.id : e.comment.text),
    ),
    ['comment:a', 'note:1', 'comment:b', 'note:2'],
  )
})

test('with no Comments, the Notes alone are the timeline', () => {
  const merged = mergeTimeline([note(1, '2026-01-02T00:00:00Z')], [])
  assert.equal(merged.length, 1)
  assert.equal(merged[0].kind, 'note')
})

test('an edited Note keeps its place, as the time it was made decides it', () => {
  const edited = {
    ...note(1, '2026-01-02T00:00:00Z'),
    edited_at: '2026-02-01T00:00:00Z',
  }
  const merged = mergeTimeline(
    [edited],
    [comment('late', '2026-01-03T00:00:00Z')],
  )
  assert.equal(merged[0].kind, 'note')
})

test('at the same time, a Comment goes before Notes, which keep their order', () => {
  const at = '2026-01-01T00:00:00Z'
  const merged = mergeTimeline([note(1, at), note(2, at)], [comment('c', at)])
  assert.deepEqual(
    merged.map((e) => e.kind),
    ['comment', 'note', 'note'],
  )
  assert.deepEqual(
    merged.filter((e) => e.kind === 'note').map((e) => e.note.id),
    [1, 2],
  )
})

test('an author is shown as You or Agent', () => {
  assert.equal(noteAuthor({ author: 'user' }), 'You')
  assert.equal(noteAuthor({ author: 'agent' }), 'Agent')
})

test('a Note says it was written by you, an Agent or cdeck in a sentence', () => {
  assert.equal(noteByWhom({ author: 'user' }), 'you')
  assert.equal(noteByWhom({ author: 'agent' }), 'an Agent')
  assert.equal(noteByWhom({ author: 'cdeck' }), 'cdeck')
})

const shown = (entries: ReturnType<typeof mergeTimeline>) =>
  entries.map((e) => (e.kind === 'note' ? `note:${e.note.id}` : `comment:${e.comment.text}`))

test('with 1 or 2 Comments, all show and none can be hidden', () => {
  for (const count of [0, 1, 2]) {
    const comments = ['a', 'b'].slice(0, count).map((text, i) => comment(text, `2026-01-0${i + 1}T00:00:00Z`))
    const merged = mergeTimeline([note(1, '2026-01-05T00:00:00Z')], comments)
    const visible = visibleTimeline(merged, false)
    assert.equal(visible.earlier, 0)
    assert.deepEqual(shown(visible.entries), shown(merged))
  }
})

test('with 3 or more Comments, only the newest shows, and every Note', () => {
  const merged = mergeTimeline(
    [note(1, '2026-01-02T00:00:00Z'), note(2, '2026-01-06T00:00:00Z')],
    [
      comment('a', '2026-01-01T00:00:00Z'),
      comment('b', '2026-01-03T00:00:00Z'),
      comment('c', '2026-01-04T00:00:00Z'),
      comment('d', '2026-01-05T00:00:00Z'),
    ],
  )
  const visible = visibleTimeline(merged, false)
  assert.equal(visible.earlier, 3)
  assert.deepEqual(shown(visible.entries), ['note:1', 'comment:d', 'note:2'])
})

test('the earlier Comments, once asked for, come back in their places', () => {
  const merged = mergeTimeline(
    [note(1, '2026-01-02T00:00:00Z')],
    [
      comment('a', '2026-01-01T00:00:00Z'),
      comment('b', '2026-01-03T00:00:00Z'),
      comment('c', '2026-01-04T00:00:00Z'),
    ],
  )
  const visible = visibleTimeline(merged, true)
  assert.equal(visible.earlier, 2)
  assert.deepEqual(shown(visible.entries), ['comment:a', 'note:1', 'comment:b', 'comment:c'])
})

test("a Note's listed files are unsaved, also once the Note is saved", () => {
  const saved = { text: 'Log', initial: '', writing: false }
  assert.equal(noteUnsaved({ ...saved, listed: true }), true)
  assert.equal(noteUnsaved({ ...saved, listed: false }), false)
})

test("a Note's changed text is unsaved while it is being written", () => {
  const writing = { initial: 'Log', writing: true, listed: false }
  assert.equal(noteUnsaved({ ...writing, text: 'Log ' }), false)
  assert.equal(noteUnsaved({ ...writing, text: 'Logs' }), true)
})
