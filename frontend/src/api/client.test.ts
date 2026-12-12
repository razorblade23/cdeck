import assert from 'node:assert/strict'
import { test } from 'node:test'
import { apiGet } from './client.ts'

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
