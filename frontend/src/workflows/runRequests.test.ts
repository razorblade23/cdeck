import assert from 'node:assert/strict'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'
import {
  acceptRun,
  answerRun,
  beginRunChildren,
  dispatchRun,
  getIssueChange,
  getOldBranch,
  getRunText,
  replyToAsking,
  resumeAttempt,
  retryRun,
  runOnTrack,
} from './runRequests.ts'

/** Calls `request` against a fake backend and returns the method and URL the browser would fetch. */
async function requested(request: () => Promise<unknown>) {
  const calls: { method?: string; url: string }[] = []
  const realFetch = globalThis.fetch
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    calls.push({ method: init?.method, url })
    return new Response('{}', { status: 200 })
  }) as typeof fetch
  try {
    await request()
  } finally {
    globalThis.fetch = realFetch
  }
  return calls
}

test('Retry posts to /api/runs/<id>/retry', async () => {
  const calls = await requested(() => retryRun(7, { limits: {}, approved: null }))
  assert.deepEqual(calls, [{ method: 'POST', url: '/api/runs/7/retry' }])
})

test('Accept posts to /api/runs/<id>/accept', async () => {
  const calls = await requested(() => acceptRun(7, { approved: null }))
  assert.deepEqual(calls, [{ method: 'POST', url: '/api/runs/7/accept' }])
})

test('Answer posts to /api/runs/<id>/answer', async () => {
  const calls = await requested(() => answerRun(7, { answer: 'yes', note: null }))
  assert.deepEqual(calls, [{ method: 'POST', url: '/api/runs/7/answer' }])
})

test('an Answer to questions posts to /api/runs/<id>/asking', async () => {
  const calls = await requested(() =>
    replyToAsking(7, { attempt_id: 4, choice: 'answer', text: 'Version 2.' }),
  )
  assert.deepEqual(calls, [{ method: 'POST', url: '/api/runs/7/asking' }])
})

test('the text-change check gets /api/runs/<id>/text-change', async () => {
  const calls = await requested(() => getIssueChange(7))
  assert.deepEqual(calls, [{ method: 'GET', url: '/api/runs/7/text-change' }])
})

test('the old-branch check gets /api/runs/<id>/old-branch', async () => {
  const calls = await requested(() => getOldBranch(7))
  assert.deepEqual(calls, [{ method: 'GET', url: '/api/runs/7/old-branch' }])
})

test('the Task text to approve gets /api/runs/<id>/text', async () => {
  const calls = await requested(() => getRunText(7))
  assert.deepEqual(calls, [{ method: 'GET', url: '/api/runs/7/text' }])
})

test('Resume posts to /api/runs/<id>/attempts/<id>/resume', async () => {
  const calls = await requested(() => resumeAttempt(7, 3))
  assert.deepEqual(calls, [{ method: 'POST', url: '/api/runs/7/attempts/3/resume' }])
})

/** Calls `request` against a fake backend and returns the JSON body it posted. */
async function postedBody(request: () => Promise<unknown>) {
  let body: unknown
  const realFetch = globalThis.fetch
  globalThis.fetch = (async (_url: string, init?: RequestInit) => {
    body = JSON.parse(String(init?.body))
    return new Response('{}', { status: 200 })
  }) as typeof fetch
  try {
    await request()
  } finally {
    globalThis.fetch = realFetch
  }
  return body
}

test('Dispatch posts to /api/tasks/<id>/runs', async () => {
  const calls = await requested(() => dispatchRun(5, { workflowId: 'w', approved: null, model: null }))
  assert.deepEqual(calls, [{ method: 'POST', url: '/api/tasks/5/runs' }])
})

test('Dispatch with a chosen model sends it', async () => {
  const body = await postedBody(() =>
    dispatchRun(5, { workflowId: 'w', approved: null, model: { agent: 'codex', model: 'gpt-5' } }),
  )
  assert.deepEqual(body, { workflow_id: 'w', approved: null, model: 'gpt-5', model_agent: 'codex' })
})

test('Dispatch with Default sends no model', async () => {
  const body = await postedBody(() => dispatchRun(5, { workflowId: 'w', approved: null, model: null }))
  assert.deepEqual(body, { workflow_id: 'w', approved: null })
})

test('a Run on the Track posts to /api/tasks/<id>/track-run with the chosen model', async () => {
  const body = await postedBody(() => runOnTrack(5, { approved: null, model: { agent: 'claude-code', model: 'sonnet' } }))
  assert.deepEqual(body, { approved: null, model: 'sonnet', model_agent: 'claude-code' })
})

test('a Run on the Track with Default sends no model', async () => {
  const body = await postedBody(() => runOnTrack(5, { approved: null, model: null }))
  assert.deepEqual(body, { approved: null })
})

test('Run children sends whether an Agent may resolve conflicts, with the plan approved', async () => {
  const start = { workflowId: 'w', digest: 'd', merge: false }
  const calls = await requested(() => beginRunChildren(5, { ...start, resolveConflicts: false }))
  assert.deepEqual(calls, [{ method: 'POST', url: '/api/tasks/5/run-children' }])
  for (const resolveConflicts of [false, true]) {
    const body = await postedBody(() => beginRunChildren(5, { ...start, resolveConflicts }))
    assert.deepEqual(body, { workflow_id: 'w', digest: 'd', merge: false, resolve_conflicts: resolveConflicts })
  }
})

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return sourceFiles(path)
    return /\.tsx?$/.test(name) && !name.endsWith('.test.ts') ? [path] : []
  })
}

// A cheap guard for literal paths only; a path held in a variable is caught by the client at runtime.
test('no module passes a path starting with /api to the API client', () => {
  const call = /\bapi(?:Get|Post|Put|Patch|Delete|Upload)\s*(?:<[^()]*>)?\(\s*[`'"]\/api\b/
  const offenders = sourceFiles(join(import.meta.dirname, '..')).filter((file) => call.test(readFileSync(file, 'utf8')))
  assert.deepEqual(offenders, [])
})
