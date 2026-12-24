import assert from 'node:assert/strict'
import test from 'node:test'
import type { Project } from './api'
import { editedProject } from './editedProject.ts'

// Only what the choice looks at, and a name to tell one version from another.
const project = (id: number, name: string, archived = false) =>
  ({ id, name, archived }) as Project

const alpha = project(1, 'alpha')
const zeta = project(2, 'zeta')
const zetaArchived = project(2, 'zeta saved since', true)

test('is the one in the list of Projects', () => {
  assert.equal(editedProject(2, [alpha, zeta], undefined, null), zeta)
})

test('is the one in the archived list once it is archived', () => {
  assert.equal(editedProject(2, [alpha], [zetaArchived], zeta), zetaArchived)
})

test('is the version last seen until the archived list has it', () => {
  assert.equal(editedProject(2, [alpha], undefined, zeta), zeta)
  assert.equal(editedProject(2, [alpha], [], zeta), zeta)
})

test('stays when the only Project is archived', () => {
  assert.equal(editedProject(2, [], undefined, zeta), zeta)
  assert.equal(editedProject(2, [], [zetaArchived], zeta), zetaArchived)
})

test('is the one in the list again after unarchiving', () => {
  const back = project(2, 'zeta back')
  assert.equal(editedProject(2, [alpha, back], [zetaArchived], zetaArchived), back)
})

test('is never another Project', () => {
  assert.equal(editedProject(2, [alpha], [project(3, 'old', true)], alpha), null)
})

test('is none while no Project is being edited', () => {
  assert.equal(editedProject(null, [alpha], [zetaArchived], zeta), null)
})
