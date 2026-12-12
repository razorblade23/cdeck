import assert from 'node:assert/strict'
import { test } from 'node:test'
import { headerControls } from './headerControls.ts'

test('keeps Desk, Board, Focus view, Inbox and Notifications direct, and the rest behind More', () => {
  assert.deepEqual(headerControls(true), {
    direct: ['desk', 'board', 'focusView', 'inbox', 'notifications'],
    rare: ['workflows', 'newProject', 'editProject', 'archivedProjects', 'settings'],
  })
})

test('offers neither New project nor Edit project before the first Project', () => {
  assert.deepEqual(headerControls(false), {
    direct: ['desk', 'board', 'focusView', 'inbox', 'notifications'],
    rare: ['workflows', 'archivedProjects', 'settings'],
  })
})

test('has Workflows in a bottom tab, not in the Menu, in the phone layout', () => {
  const { direct, rare } = headerControls(true, true)
  assert.ok(![...direct, ...rare].includes('workflows'))
  assert.deepEqual(rare, ['newProject', 'editProject', 'archivedProjects', 'settings'])
})
