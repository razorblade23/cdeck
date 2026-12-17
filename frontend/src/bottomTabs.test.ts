import assert from 'node:assert/strict'
import { test } from 'node:test'
import { bottomTabs } from './bottomTabs.ts'

const none = null

test('shows Desk, Board and Workflows on a phone, marking the page open', () => {
  assert.deepEqual(bottomTabs('desk', 1, none), [
    { key: 'desk', path: '/', label: 'Desk', current: true },
    { key: 'board', path: '/board', label: 'Board', current: false },
    { key: 'workflows', path: '/workflows', label: 'Workflows', current: false },
  ])
  for (const page of ['board', 'workflows'] as const) {
    assert.deepEqual(
      bottomTabs(page, 1, none)?.filter((t) => t.current).map((t) => t.key),
      [page],
    )
  }
})

test('marks no tab while the Inbox, a Project screen or Settings is open', () => {
  for (const place of ['inbox', 'newProject', 'editProject', 'archivedProjects', 'settings'] as const) {
    const tabs = bottomTabs(place, 1, none)
    assert.equal(tabs?.length, 3, place)
    assert.ok(!tabs?.some((t) => t.current), place)
  }
})

test('the Desk tab carries the number of Needs you items, and says so for a screen reader', () => {
  const desk = bottomTabs('desk', 1, { text: '3', label: '3 items need you' })?.[0]
  assert.equal(desk?.label, 'Desk')
  assert.equal(desk?.count, '3')
  assert.equal(desk?.ariaLabel, 'Desk, 3 items need you')
})

test('has no tabs in two or three panes', () => {
  assert.equal(bottomTabs('desk', 2, none), null)
  assert.equal(bottomTabs('desk', 3, none), null)
})

test('has no tabs on a page that is a full screen of its own', () => {
  assert.equal(bottomTabs(null, 1, none), null)
})
