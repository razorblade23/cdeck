import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  createWorkflowFile,
  deleteWorkflowFile,
  duplicateWorkflowFile,
  getWorkflowFile,
  renameWorkflowFile,
  saveWorkflowFile,
  validateWorkflowText,
} from './fileRequests.ts'

/** Calls `request` against a fake backend and returns what the browser would send. */
async function requested(request: () => Promise<unknown>) {
  const calls: { method?: string; url: string; body?: unknown }[] = []
  const realFetch = globalThis.fetch
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    const body = typeof init?.body === 'string' ? JSON.parse(init.body) : undefined
    calls.push({ method: init?.method, url, body })
    return new Response('{}', { status: 200 })
  }) as typeof fetch
  try {
    await request()
  } finally {
    globalThis.fetch = realFetch
  }
  return calls
}

// A badly named file is listed, so its id can hold what an address cannot.
test('reading a file escapes its id', async () => {
  const calls = await requested(() => getWorkflowFile('my flow?#1'))
  assert.deepEqual(calls, [
    { method: 'GET', url: '/api/workflow-files/my%20flow%3F%231', body: undefined },
  ])
})

test('validating posts the unsaved text', async () => {
  const calls = await requested(() => validateWorkflowText('triage', 'version: 1\n'))
  assert.deepEqual(calls, [
    {
      method: 'POST',
      url: '/api/workflow-files/triage/validate',
      body: { text: 'version: 1\n' },
    },
  ])
})

test('saving puts the text, the version read and what was agreed to', async () => {
  const calls = await requested(() =>
    saveWorkflowFile('triage', { text: 'a\n', version: 'v1', overwrite: true }),
  )
  assert.deepEqual(calls, [
    {
      method: 'PUT',
      url: '/api/workflow-files/triage',
      body: { text: 'a\n', version: 'v1', overwrite: true },
    },
  ])
})

test('creating posts the file name and the Projects', async () => {
  const calls = await requested(() => createWorkflowFile({ id: 'triage', projects: ['web'] }))
  assert.deepEqual(calls, [
    { method: 'POST', url: '/api/workflow-files', body: { id: 'triage', projects: ['web'] } },
  ])
})

test('creating from a template posts which, and the confirmation of what it widens', async () => {
  const vars = {
    id: 'mine',
    projects: ['web'],
    template: 'triage' as const,
    confirm_widening: true,
  }
  const calls = await requested(() => createWorkflowFile(vars))
  assert.deepEqual(calls, [{ method: 'POST', url: '/api/workflow-files', body: vars }])
})

test('renaming posts the new name and the version read', async () => {
  const calls = await requested(() =>
    renameWorkflowFile('my flow', { new_id: 'flow', version: 'v1' }),
  )
  assert.deepEqual(calls, [
    {
      method: 'POST',
      url: '/api/workflow-files/my%20flow/rename',
      body: { new_id: 'flow', version: 'v1' },
    },
  ])
})

test('duplicating posts the name of the copy', async () => {
  const calls = await requested(() =>
    duplicateWorkflowFile('triage', { new_id: 'triage-copy' }),
  )
  assert.deepEqual(calls, [
    {
      method: 'POST',
      url: '/api/workflow-files/triage/duplicate',
      body: { new_id: 'triage-copy' },
    },
  ])
})

test('copying to a Project posts which, and the confirmation of what it widens', async () => {
  const vars = { new_id: 'triage-web', project: 'web', confirm_widening: true }
  const calls = await requested(() => duplicateWorkflowFile('triage', vars))
  assert.deepEqual(calls, [
    { method: 'POST', url: '/api/workflow-files/triage/duplicate', body: vars },
  ])
})

test('deleting sends the version read', async () => {
  const calls = await requested(() => deleteWorkflowFile('triage', 'v1'))
  assert.deepEqual(calls, [
    { method: 'DELETE', url: '/api/workflow-files/triage', body: { version: 'v1' } },
  ])
})
