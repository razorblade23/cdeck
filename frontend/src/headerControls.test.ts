import assert from 'node:assert/strict'
import { test } from 'node:test'
import { WIDE_NAV, hasCaptureButton, menuGroups } from './headerControls.ts'

test('keeps the pages together in the wide header, and the rest behind More', () => {
  assert.deepEqual(WIDE_NAV, ['desk', 'board', 'workflows', 'inbox'])
  assert.deepEqual(menuGroups(true, false), [
    ['newProject', 'editProject'],
    ['archivedProjects', 'settings'],
  ])
})

test('offers neither New project nor Edit project before the first Project', () => {
  assert.deepEqual(menuGroups(false, false), [['archivedProjects', 'settings']])
  assert.deepEqual(menuGroups(false, true), [
    ['desk', 'board', 'focusView', 'inbox'],
    ['notifications'],
    ['archivedProjects', 'settings'],
  ])
})

test('has all but Workflows, which is a bottom tab, in the Menu in the phone layout', () => {
  assert.deepEqual(menuGroups(true, true), [
    ['desk', 'board', 'focusView', 'inbox'],
    ['notifications'],
    ['newProject', 'editProject'],
    ['archivedProjects', 'settings'],
  ])
})

test('has Capture idea in the phone layout, and with touch input at any width', () => {
  assert.equal(hasCaptureButton(true, false), true)
  assert.equal(hasCaptureButton(true, true), true)
  assert.equal(hasCaptureButton(false, true), true)
  assert.equal(hasCaptureButton(false, false), false)
})

test('never lists Capture idea among the controls, so the phone Menu has no duplicate', () => {
  assert.ok(!menuGroups(true, true).flat().some((c) => (c as string) === 'capture'))
})
