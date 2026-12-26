import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { DOCS_URL } from './docsSite.ts'

test('points at where the website is published', () => {
  const config = readFileSync(new URL('../../website/astro.config.mjs', import.meta.url), 'utf8')
  const site = /site: '([^']+)'/.exec(config)?.[1]
  const base = /base: '([^']+)'/.exec(config)?.[1]
  assert.equal(DOCS_URL, `${site}${base}/`)
})
