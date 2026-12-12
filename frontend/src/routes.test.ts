import assert from 'node:assert/strict'
import { test } from 'node:test'
import { runIdOfPath, runPath } from './routes.ts'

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
