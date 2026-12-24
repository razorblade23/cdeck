import assert from 'node:assert/strict'
import { test } from 'node:test'
import { MutationObserver, QueryClient } from '@tanstack/react-query'
import { ApiError } from '../api/client.ts'
import { discardDraftMutation } from './discardDraft.ts'
import { workflowRows } from './workflowRows.ts'

const SHOWN = '2026-12-20T10:00:00.123456+00:00'

const draftA = {
  file_id: 'triage',
  is_new: true,
  text: 'name: x',
  version: null,
  task_id: null,
  task_number: null,
  reason: 'Draft A.',
  created_at: SHOWN,
}

/** Discards the Draft on A's row against a backend that answers `response`. */
async function discardShown(response: Response) {
  const [row] = workflowRows([], [draftA])
  const queryClient = new QueryClient()
  queryClient.setQueryData(['workflow-drafts'], [draftA])
  const calls: { method?: string; url: string }[] = []
  const realFetch = globalThis.fetch
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    calls.push({ method: init?.method, url })
    return response
  }) as typeof fetch
  let error: unknown = null
  try {
    const observer = new MutationObserver(queryClient, discardDraftMutation(queryClient))
    await observer.mutate({ fileId: row.id, submitted: row.draft!.createdAt })
  } catch (caught) {
    error = caught
  } finally {
    globalThis.fetch = realFetch
  }
  const invalidated = queryClient.getQueryState(['workflow-drafts'])!.isInvalidated
  queryClient.clear()
  return { calls, error, invalidated }
}

test('discarding names the revision of the Draft that was shown', async () => {
  const { calls } = await discardShown(new Response(null, { status: 204 }))
  assert.deepEqual(calls, [
    {
      method: 'DELETE',
      url: `/api/workflow-drafts/triage?submitted=${encodeURIComponent(SHOWN)}`,
    },
  ])
})

test('a refused discard reads the Drafts again and keeps why it was refused', async () => {
  const body = { reason: 'draft_replaced', message: 'It was replaced, so it was kept.' }
  const { error, invalidated } = await discardShown(
    new Response(JSON.stringify(body), { status: 409 }),
  )
  assert.ok(error instanceof ApiError)
  assert.equal(error.reason, body.reason)
  assert.equal(error.message, body.message)
  assert.equal(invalidated, true)
})

test('a discard reads the Drafts again', async () => {
  const { error, invalidated } = await discardShown(new Response(null, { status: 204 }))
  assert.equal(error, null)
  assert.equal(invalidated, true)
})
