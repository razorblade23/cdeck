import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { test } from 'node:test'
import { DOCS_URL, stepDocsUrl } from './docsSite.ts'
import { KIND_LABELS } from './workflows/stepCard.ts'
import type { StepKind } from './workflows/stepTree'

test('points at where the website is published', () => {
  const config = readFileSync(new URL('../../website/astro.config.mjs', import.meta.url), 'utf8')
  const site = /site: '([^']+)'/.exec(config)?.[1]
  const base = /base: '([^']+)'/.exec(config)?.[1]
  assert.equal(DOCS_URL, `${site}${base}/`)
})

test('every kind of Step has a public page', () => {
  const kinds = Object.keys(KIND_LABELS) as StepKind[]
  assert.equal(kinds.length, 12)
  for (const kind of kinds) {
    const slug = stepDocsUrl(kind).slice(DOCS_URL.length, -1)
    const page = new URL(`../../website/src/content/docs/${slug}.mdx`, import.meta.url)
    assert.ok(existsSync(page), `${kind} has no page ${slug}`)
  }
})
