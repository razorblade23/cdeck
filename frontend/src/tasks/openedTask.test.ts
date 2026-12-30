import assert from 'node:assert/strict'
import { test } from 'node:test'
import { pickOpenedTask } from './openedTask.ts'

const task = (id: number, project_id = 1) => ({ id, project_id })
const pending = { data: undefined, isPending: true, error: null }
const asked = { openId: 2, projectId: 1, boardRead: true, listed: undefined, lastRead: task(1) }

test('the Task on screen stays, and counts as loading another, while another is read', () => {
  const opened = pickOpenedTask({ ...asked, reading: pending })
  assert.deepEqual(opened.shown, task(1))
  assert.equal(opened.loadingAnother, true)
  assert.equal(opened.failed, null)
})

test('the Task asked for takes its place once read, or listed', () => {
  for (const change of [
    { reading: { data: task(2), isPending: false, error: null } },
    { listed: task(2), reading: pending },
  ]) {
    const opened = pickOpenedTask({ ...asked, ...change })
    assert.deepEqual(opened.shown, task(2))
    assert.deepEqual(opened.openedFrom, task(2))
    assert.equal(opened.loadingAnother, false)
  }
})

test('a failed read goes back to the Task on screen, and says why', () => {
  const reading = { data: undefined, isPending: false, error: new Error('Task not found') }
  assert.deepEqual(pickOpenedTask({ ...asked, reading }).failed, {
    backTo: 1,
    reason: 'Task not found',
  })
})

test('a Task of another Project is one that could not be read', () => {
  const reading = { data: task(2, 9), isPending: false, error: null }
  assert.deepEqual(pickOpenedTask({ ...asked, reading }).failed, {
    backTo: 1,
    reason: 'It belongs to another Project.',
  })
})

test('the open Task itself being gone closes the panel, with nothing to go back to', () => {
  const reading = { data: undefined, isPending: false, error: new Error('Task not found') }
  const opened = pickOpenedTask({ ...asked, openId: 1, reading })
  assert.equal(opened.shown, undefined)
  assert.equal(opened.failed, null)
})

test('with nothing on screen, or no Task asked for, nothing stands in', () => {
  assert.equal(pickOpenedTask({ ...asked, lastRead: undefined, reading: pending }).shown, undefined)
  assert.equal(pickOpenedTask({ ...asked, openId: null, reading: pending }).shown, undefined)
  assert.equal(pickOpenedTask({ ...asked, boardRead: false, reading: pending }).shown, undefined)
})
