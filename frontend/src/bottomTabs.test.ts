import assert from 'node:assert/strict'
import { test } from 'node:test'
import { bottomTabs } from './bottomTabs.ts'

const none = null

test('shows Desk, Board and Workflows on a phone, marking the page open', () => {
  assert.deepEqual(bottomTabs('/', 1, none), [
    { key: 'desk', path: '/', label: 'Desk', current: true },
    { key: 'board', path: '/board', label: 'Board', current: false },
    { key: 'workflows', path: '/workflows', label: 'Workflows', current: false },
  ])
  assert.equal(bottomTabs('/board', 1, none)?.find((t) => t.current)?.key, 'board')
  assert.equal(bottomTabs('/workflows', 1, none)?.find((t) => t.current)?.key, 'workflows')
})

test('the Desk tab carries the number of Needs you items, and says so for a screen reader', () => {
  const desk = bottomTabs('/', 1, { text: '3', label: '3 items need you' })?.[0]
  assert.equal(desk?.label, 'Desk 3')
  assert.equal(desk?.ariaLabel, 'Desk, 3 items need you')
})

test('has no tabs in two or three panes', () => {
  assert.equal(bottomTabs('/', 2, none), null)
  assert.equal(bottomTabs('/', 3, none), null)
})

test('has no tabs on a Run, the Focus view or a Terminal, which are full screens', () => {
  for (const path of ['/runs/4', '/focus', '/tasks/3/terminal']) {
    assert.equal(bottomTabs(path, 1, none), null, path)
  }
})
