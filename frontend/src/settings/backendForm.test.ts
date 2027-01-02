import assert from 'node:assert/strict'
import { test } from 'node:test'
import { backendBody, EMPTY_BACKEND, isBackendChanged } from './backendForm.ts'

const typed = { name: ' local ', address: ' http://box:11434 ', model: ' gemma4:e4b ' }

test('a blank context size means 16384', () => {
  assert.deepEqual(backendBody({ ...typed, contextSize: ' ' }), {
    name: 'local',
    address: 'http://box:11434',
    model: 'gemma4:e4b',
    context_size: 16384,
  })
})

test('a context size that is typed is kept', () => {
  const body = backendBody({ ...typed, contextSize: '4096' })
  assert.equal(typeof body === 'string' ? null : body.context_size, 4096)
})

test('a context size that is not a whole number of 1 or more is refused', () => {
  for (const contextSize of ['0', '-5', '1.5', 'big']) {
    assert.equal(typeof backendBody({ ...typed, contextSize }), 'string', contextSize)
  }
})

test('the empty form offers Ollama’s usual address and the default context size', () => {
  assert.equal(EMPTY_BACKEND.address, 'http://localhost:11434')
  assert.equal(EMPTY_BACKEND.contextSize, '16384')
})

test('a form has changes while any field differs from what it opened with', () => {
  assert.equal(isBackendChanged({ ...EMPTY_BACKEND }, EMPTY_BACKEND), false)
  for (const key of ['name', 'address', 'model', 'contextSize'] as const) {
    assert.equal(isBackendChanged({ ...EMPTY_BACKEND, [key]: 'x' }, EMPTY_BACKEND), true, key)
  }
})
