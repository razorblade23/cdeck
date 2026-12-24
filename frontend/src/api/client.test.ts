import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError, apiGet } from './client.ts'

test('prefixes the path with /api exactly once', async () => {
  const urls: string[] = []
  globalThis.fetch = (async (url: string) => {
    urls.push(url)
    return new Response('[]', { status: 200 })
  }) as typeof fetch
  await apiGet('/desk')
  assert.deepEqual(urls, ['/api/desk'])
})

test('rejects a path that already starts with /api', async () => {
  let called = false
  globalThis.fetch = (async () => {
    called = true
    return new Response('<!doctype html>', { status: 200 })
  }) as typeof fetch
  await assert.rejects(apiGet('/api/desk'), /already prefixed|\/api/)
  assert.equal(called, false)
})

test('a JSON 404 rejects with an ApiError that has the status', async () => {
  globalThis.fetch = (async () =>
    new Response('{"detail":"Not Found"}', {
      status: 404,
      headers: { 'Content-Type': 'application/json' },
    })) as typeof fetch
  await assert.rejects(apiGet('/missing'), (error) => {
    assert.ok(error instanceof ApiError)
    assert.equal(error.status, 404)
    return true
  })
})
