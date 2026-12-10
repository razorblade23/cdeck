import assert from 'node:assert/strict'
import { test } from 'node:test'
import rehypeStringify from 'rehype-stringify'
import remarkParse from 'remark-parse'
import remarkRehype from 'remark-rehype'
import { unified } from 'unified'
import { flattenMarkdown, rehypePlugins, remarkPlugins, remarkRehypeOptions } from './markdown.ts'

function html(text: string, idPrefix = 'a', baseUrl?: string): string {
  return String(
    unified()
      .use(remarkParse)
      .use(remarkPlugins)
      .use(remarkRehype, {
        allowDangerousHtml: true,
        ...remarkRehypeOptions(idPrefix),
      })
      .use(rehypePlugins(idPrefix, baseUrl))
      .use(rehypeStringify)
      .processSync(text),
  )
}

test('flattens markdown to plain text without its markers', () => {
  assert.equal(
    flattenMarkdown(
      '# Title\n\nSome **bold**, _em_, ~~gone~~ and `code` with [a link](http://x.y).',
    ),
    'Title\nSome bold, em, gone and code with a link.',
  )
})

test('flattens lists, quotes and images to their text', () => {
  assert.equal(
    flattenMarkdown('- one\n- [x] two\n\n> quoted\n\n![alt text](http://x/y.png)'),
    'one\ntwo\nquoted\nalt text',
  )
})

test('flattening drops raw HTML', () => {
  assert.equal(flattenMarkdown('a <b>b</b><!-- hidden --> c'), 'a b c')
})

test('strips script, style, iframe, form and event handlers', () => {
  const out = html(
    '<script>alert(1)</script><style>p{}</style><iframe src="http://x"></iframe>' +
      '<form action="http://x"><input name="a"></form><p onclick="x()">hi</p>',
  )
  assert.doesNotMatch(out, /<script|<style|<iframe|<form|onclick|alert/)
  assert.match(out, /<p>hi<\/p>/)
})

test('keeps the GitHub-like subset', () => {
  const out = html(
    '<details><summary>S</summary>body</details> <kbd>K</kbd> x<sub>1</sub><sup>2</sup><br>',
  )
  for (const tag of ['details', 'summary', 'kbd', 'sub', 'sup', 'br']) {
    assert.match(out, new RegExp(`<${tag}`))
  }
})

test('an image is a link labelled with its alt text, or its address', () => {
  assert.match(html('![A cat](http://x/cat.png)'), /<a href="http:\/\/x\/cat\.png"[^>]*>A cat<\/a>/)
  assert.match(
    html('![](http://x/cat.png)'),
    /<a href="http:\/\/x\/cat\.png"[^>]*>http:\/\/x\/cat\.png<\/a>/,
  )
  assert.doesNotMatch(html('<img src="http://x/a.png" onerror="x()">'), /<img|onerror/)
  assert.doesNotMatch(html('![a](javascript:alert(1))'), /javascript/)
})

test('links open in a new tab, footnote links do not', () => {
  assert.match(
    html('[a](http://x.y)'),
    /<a href="http:\/\/x\.y" target="_blank" rel="noreferrer noopener">a<\/a>/,
  )
  assert.match(html('see http://x.y'), /target="_blank"/)
  assert.doesNotMatch(html('a[^1]\n\n[^1]: note'), /target=/)
})

test('renders tables, strikethrough and read-only task lists', () => {
  assert.match(html('|a|b|\n|-|-|\n|1|2|'), /<table>/)
  assert.match(html('~~x~~'), /<del>x<\/del>/)
  assert.match(html('- [x] done'), /<input type="checkbox" checked disabled/)
})

function footnoteLinks(out: string) {
  const ids = [...out.matchAll(/\bid="([^"]*)"/g)].map((m) => m[1])
  const hrefs = [...out.matchAll(/href="#([^"]*)"/g)].map((m) => m[1])
  return { ids, hrefs }
}

test('every footnote link points at an id that exists', () => {
  const { ids, hrefs } = footnoteLinks(html('Text[^1].\n\n[^1]: The note.'))
  assert.ok(hrefs.length >= 2)
  for (const href of hrefs) assert.ok(ids.includes(href), `${href} not in ${ids.join(', ')}`)
})

test('footnote ids differ between texts with different prefixes', () => {
  const text = 'Text[^1].\n\n[^1]: The note.'
  const first = footnoteLinks(html(text, 'one'))
  const second = footnoteLinks(html(text, 'two'))
  assert.ok(first.ids.length > 0)
  for (const id of first.ids) assert.ok(!second.ids.includes(id))
})

test('an image inside a link becomes text, not a nested link', () => {
  const out = html('[![build](badge.svg)](https://ci.example)')
  assert.equal((out.match(/<a /g) ?? []).length, 1)
  assert.ok(out.includes('>build</a>'))
})

test('raw HTML ids and names are prefixed, not left to clobber the page', () => {
  const out = html('<a id="x" name="y">z</a>')
  assert.match(out, /id="user-content-x"/)
  assert.match(out, /name="user-content-y"/)
  assert.doesNotMatch(out, /\bid="x"|\bname="y"/)
})

test("footnote ids carry the sanitizer's prefix and the instance's", () => {
  const { ids, hrefs } = footnoteLinks(html('Text[^1].\n\n[^1]: The note.', 'one'))
  assert.ok(ids.includes('user-content-one-fn-1'))
  assert.ok(ids.includes('user-content-one-footnote-label'))
  assert.ok(hrefs.every((href) => href.startsWith('user-content-one-')))
  assert.match(
    html('Text[^1].\n\n[^1]: n', 'one'),
    /aria-describedby="user-content-one-footnote-label"/,
  )
})

test('flattening keeps the text of raw HTML blocks', () => {
  assert.equal(
    flattenMarkdown('<details><summary>Next</summary>run migrations</details>'),
    'Next run migrations',
  )
})

test('a single line break is kept', () => {
  assert.match(html('a\nb'), /<p>a<br>\nb<\/p>/)
})

const ISSUE = 'https://github.com/owner/repo/issues/12'

test('relative links resolve against the Issue on GitHub', () => {
  assert.match(
    html('[x](/owner/repo/blob/main/x.md)', 'a', ISSUE),
    /<a href="https:\/\/github\.com\/owner\/repo\/blob\/main\/x\.md" target="_blank"/,
  )
  assert.match(
    html('[pr](../pull/3)', 'a', ISSUE),
    /<a href="https:\/\/github\.com\/owner\/repo\/pull\/3" target="_blank"/,
  )
  assert.match(
    html('<a href="../pull/3">pr</a>', 'a', ISSUE),
    /<a href="https:\/\/github\.com\/owner\/repo\/pull\/3"/,
  )
})

test('relative image addresses resolve the same way', () => {
  assert.match(
    html('![shot](/owner/repo/raw/main/a.png)', 'a', ISSUE),
    /<a href="https:\/\/github\.com\/owner\/repo\/raw\/main\/a\.png"[^>]*>shot<\/a>/,
  )
})

test('without a base, a relative link is its label, as plain text', () => {
  assert.equal(html('[x](/owner/repo/blob/main/x.md)'), '<p>x</p>')
  assert.equal(html('see [the **pr**](../pull/3)'), '<p>see the <strong>pr</strong></p>')
  assert.equal(html('![shot](a.png)'), '<p>shot</p>')
})

test('fragment and absolute links are not resolved', () => {
  const footnote = html('a[^1]\n\n[^1]: note', 'a', ISSUE)
  assert.match(footnote, /href="#user-content-a-fn-1"/)
  assert.doesNotMatch(footnote, /github\.com/)
  assert.match(html('[a](http://x.y/z)', 'a', ISSUE), /href="http:\/\/x\.y\/z"/)
  assert.match(html('[m](mailto:a@b.c)', 'a', ISSUE), /href="mailto:a@b\.c"/)
  assert.match(html('[m](mailto:a@b.c)'), /href="mailto:a@b\.c"/)
})

test('a resolved link is http(s) only, and unsafe protocols stay out', () => {
  assert.doesNotMatch(html('[a](javascript:alert(1))', 'a', ISSUE), /javascript|href/)
  assert.doesNotMatch(html('[a](x)', 'a', 'javascript:alert(1)//'), /href|javascript/)
  assert.doesNotMatch(html('[a](x)', 'a', 'not a url'), /href/)
})

test('an in-page link already pointing at a clobbered id is not prefixed twice', () => {
  assert.match(html('<a href="#user-content-x">x</a>'), /href="#user-content-x"/)
  assert.match(html('<a href="#x">x</a>'), /href="#user-content-x"/)
})

test('flattening parts words at inline HTML tags', () => {
  assert.equal(flattenMarkdown('Line one<br>Line two'), 'Line one Line two')
})

test('flattening decodes entities in raw HTML', () => {
  assert.equal(flattenMarkdown('<p>A &amp; B</p>'), 'A & B')
  assert.equal(flattenMarkdown('<p>&#65;&#x42; &lt;c&gt;</p>'), 'AB <c>')
})

test('highlights fenced code in a common language', () => {
  const ts = html('```ts\nconst x: number = 1\n```')
  assert.match(ts, /<code class="hljs language-ts">/)
  assert.match(ts, /<span class="hljs-keyword">const<\/span>/)
  const py = html('```python\ndef f():\n    return 1\n```')
  assert.match(py, /<span class="hljs-keyword">def<\/span>/)
})

test('leaves code without a known language unhighlighted', () => {
  assert.equal(html('```\nconst x = 1\n```'), '<pre><code>const x = 1\n</code></pre>')
  assert.equal(
    html('```nosuchlang\nconst x = 1\n```'),
    // rehype-highlight still adds the `hljs` class to a block that names a language; no spans.
    '<pre><code class="hljs language-nosuchlang">const x = 1\n</code></pre>',
  )
})

test('leaves a raw-HTML code block with markup inside it as it was', () => {
  const out = html('<pre><code class="language-js">see <a href="https://e.com">docs</a></code></pre>')
  assert.doesNotMatch(out, /hljs/)
  assert.match(out, /<code class="language-js">see <a href="https:\/\/e\.com"[^>]*>docs<\/a><\/code>/)
  assert.match(out, /target="_blank"/)
  assert.match(out, /rel="[^"]*noopener/)
})

test('highlighted class names carry the classes the stylesheet targets', () => {
  const out = html('```js\nclass A extends B {}\n```')
  assert.match(out, /<span class="hljs-title class_">A<\/span>/)
  assert.match(out, /<span class="hljs-title class_ inherited__">B<\/span>/)
})

test('never highlights inline code', () => {
  const out = html('Use `const x = 1` here')
  assert.doesNotMatch(out, /hljs/)
  assert.match(out, /<code>const x = 1<\/code>/)
})

test('raw HTML in a fence is text, and dangerous HTML elsewhere is still stripped', () => {
  const out = html('```html\n<script>alert(1)</script>\n```\n\n<script>alert(2)</script>\n\nok')
  assert.match(out, /&#x3C;/)
  assert.doesNotMatch(out, /<script/)
  assert.match(out, /alert\(1\)/)
  assert.doesNotMatch(out, /alert\(2\)/)
})
