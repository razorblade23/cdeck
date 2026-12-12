import assert from 'node:assert/strict'
import { test } from 'node:test'
import { isBoardPath, isDeskPath, runIdOfPath, runPath } from './routes.ts'

test('names the page of a Run by its id', () => {
  assert.equal(runPath(12), '/runs/12')
})

test('reads the Run a path asks for', () => {
  assert.equal(runIdOfPath('/runs/12'), 12)
  assert.equal(runIdOfPath('/runs/12/'), 12)
})

test('reads no Run from other paths or ids that are not whole numbers above zero', () => {
  for (const path of ['/', '/runs', '/runs/', '/runs/abc', '/runs/0', '/runs/-3', '/runs/1.5', '/runs/12/x', '/focus']) {
    assert.equal(runIdOfPath(path), null, path)
  }
})

test('the Desk is at the root and the Board at /board', () => {
  assert.equal(isDeskPath('/'), true)
  assert.equal(isBoardPath('/'), false)
  assert.equal(isBoardPath('/board'), true)
  assert.equal(isBoardPath('/board/'), true)
  assert.equal(isDeskPath('/board'), false)
})

test('a Run, the Focus view, Workflows and a Terminal are not the Desk', () => {
  for (const path of ['/runs/12', '/focus', '/workflows', '/tasks/3/terminal']) {
    assert.equal(isDeskPath(path), false, path)
  }
})

test('a path the app has no page for is the Desk', () => {
  assert.equal(isDeskPath('/nowhere'), true)
  assert.equal(isDeskPath('/runs/abc'), true)
})
