// Fails the build on a broken internal link in dist/: a page, file or anchor that isn't there, or a
// link that forgets the base path. Also those of the README and the app to the site. External links
// are not followed.
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

const SITE = 'https://razorblade23.github.io'
const BASE = '/cdeck'
const dist = fileURLToPath(new URL('../dist', import.meta.url))

const pages = new Map()
for (const name of readdirSync(dist, { recursive: true })) {
  if (!name.endsWith('.html')) continue
  // Scripts, styles and comments hold strings that are not links.
  const html = readFileSync(join(dist, name), 'utf8').replace(
    /<!--[\s\S]*?-->|(<(script|style)\b[^>]*>)[\s\S]*?<\/\2>/g,
    '$1',
  )
  pages.set(join(dist, name), {
    url: `${BASE}/${name.replace(/(^|\/)index\.html$/, '$1')}`,
    tags: html.match(/<[a-z][^<>]*(?:"[^"]*"[^<>]*)*>/gi) ?? [],
  })
}

const attributes = (tag) =>
  Object.fromEntries(
    [...tag.matchAll(/\s([\w:-]+)="([^"]*)"/g)].map(([, name, value]) => [name, value.replaceAll('&amp;', '&')]),
  )

const ids = new Map(
  [...pages].map(([file, { tags }]) => [file, new Set(tags.map((tag) => attributes(tag).id).filter(Boolean))]),
)

function problem(link, from) {
  let url
  try {
    url = new URL(link, SITE + from)
  } catch {
    return 'not an address'
  }
  if (url.origin !== SITE) return null
  if (url.pathname !== BASE && !url.pathname.startsWith(`${BASE}/`)) return `not under ${BASE}/`
  let file = join(dist, decodeURIComponent(url.pathname.slice(BASE.length)))
  if (existsSync(file) && statSync(file).isDirectory()) file = join(file, 'index.html')
  if (!existsSync(file)) return 'no such page or file'
  const anchor = decodeURIComponent(url.hash.slice(1))
  if (anchor && anchor !== '_top' && ids.has(file) && !ids.get(file).has(anchor)) return 'no such anchor'
  return null
}

const broken = []
for (const [file, { url, tags }] of pages) {
  for (const tag of tags) {
    const given = attributes(tag)
    // The canonical address of the 404 page is no page.
    if (given.rel === 'canonical') continue
    const links = ['href', 'src', 'poster', 'data-src'].map((name) => given[name])
    links.push(...(given.srcset?.split(',').map((source) => source.trim().split(/\s+/)[0]) ?? []))
    for (const link of links) {
      if (!link || /^(data|mailto):/.test(link)) continue
      const found = problem(link, url)
      if (found) broken.push(`${relative(dist, file)}: ${link} (${found})`)
    }
  }
}

// What points to the site from outside it.
const repository = fileURLToPath(new URL('../..', import.meta.url))
for (const name of ['README.md', 'CONTRIBUTING.md', 'docs/README.md', 'docs/website.md', 'frontend/src/docsSite.ts']) {
  const text = readFileSync(join(repository, name), 'utf8')
  for (const [link] of text.matchAll(/https:\/\/razorblade23\.github\.io\/cdeck[^\s)>'"`]*/g)) {
    const found = problem(link, `${BASE}/`)
    if (found) broken.push(`${name}: ${link} (${found})`)
  }
}

if (broken.length > 0) {
  console.error(`${broken.length} broken internal link(s):\n  ${broken.join('\n  ')}`)
  process.exit(1)
}
console.log(`Internal links of ${pages.size} pages are fine.`)
