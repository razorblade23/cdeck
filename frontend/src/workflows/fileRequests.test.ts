import assert from 'node:assert/strict'
import { test } from 'node:test'
import { getWorkflowFile, saveWorkflowFile, validateWorkflowText } from './fileRequests.ts'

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
