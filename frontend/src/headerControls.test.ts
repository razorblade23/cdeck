import assert from 'node:assert/strict'
import { test } from 'node:test'
import { headerControls } from './headerControls.ts'

test('keeps Focus view, Inbox and Notifications direct, and the rest behind More', () => {
  assert.deepEqual(headerControls(true), {
    direct: ['focusView', 'inbox', 'notifications'],
    rare: ['workflows', 'newProject', 'editProject', 'archivedProjects', 'settings'],
  })
})

test('offers neither New project nor Edit project before the first Project', () => {
  assert.deepEqual(headerControls(false), {
    direct: ['focusView', 'inbox', 'notifications'],
    rare: ['workflows', 'archivedProjects', 'settings'],
  })
})
