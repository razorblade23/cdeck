import assert from 'node:assert/strict'
import { test } from 'node:test'
import rehypeStringify from 'rehype-stringify'
import remarkParse from 'remark-parse'
import remarkRehype from 'remark-rehype'
import { unified } from 'unified'
import {
  concealNothingRemarkPlugins,
  flattenMarkdown,
  markUnseen,
  rehypePlugins,
  remarkPlugins,
  remarkRehypeOptions,
  showsAsWritten,
  taskNumberOfHref,
} from './markdown.ts'

function html(
  text: string,
  idPrefix = 'a',
  baseUrl?: string,
  repo?: string,
  plugins = remarkPlugins,
): string {
  return String(
    unified()
      .use(remarkParse)
      .use(plugins)
      .use(remarkRehype, {
        allowDangerousHtml: true,
        ...remarkRehypeOptions,
      })
      .use(rehypePlugins(idPrefix, baseUrl, repo))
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
  assert.match(out, /id="user-content-a-x"/)
  assert.match(out, /name="user-content-a-y"/)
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
  assert.match(html('<a href="#user-content-x">x</a>'), /href="#user-content-a-x"/)
  assert.match(html('<a href="#x">x</a>'), /href="#user-content-a-x"/)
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

/** Every `id` and `name` in the output, and the targets of its in-page links, percent-decoded. */
function anchors(out: string) {
  const targets = [...out.matchAll(/\s(?:id|name)="([^"]*)"/g)].map((m) => m[1])
  const hrefs = [...out.matchAll(/href="#([^"]*)"/g)].map((m) => decodeURIComponent(m[1]))
  return { targets, hrefs }
}

/** The ids of the headings in the output, without the prefix of the instance `a`. */
function slugs(text: string) {
  const ids = [...html(text).matchAll(/<h[1-6][^>]*? id="([^"]*)"/g)].map((m) => m[1])
  for (const id of ids) assert.ok(id.startsWith('user-content-a-'), id)
  return ids.map((id) => id.slice('user-content-a-'.length))
}

test("headings get GitHub's slugs as ids, markdown and raw HTML alike", () => {
  assert.deepEqual(slugs('# Getting Started\n\n## `npm` & you, *again*!'), [
    'getting-started',
    'npm--you-again',
  ])
  assert.deepEqual(slugs('## Über uns'), ['über-uns'])
  assert.deepEqual(slugs('<h3>\n  Raw <b>heading</b>\n</h3>'), ['raw-heading'])
})

test('repeated headings are numbered, afresh for each text', () => {
  const text = '## Setup\n\n## Setup\n\n## Setup'
  assert.deepEqual(slugs(text), ['setup', 'setup-1', 'setup-2'])
  assert.deepEqual(slugs(text), ['setup', 'setup-1', 'setup-2'])
})

test("an image's alt text is not part of a heading's slug", () => {
  assert.deepEqual(slugs('## Build ![passing](badge.svg)'), ['build-'])
})

test('a heading with its own id keeps it and gets no slug', () => {
  assert.deepEqual(slugs('<h2 id="mine">Title</h2>'), ['mine'])
})

test('every in-page link points at an id or name in the same text', () => {
  const out = html(
    [
      '[a](#setup) [b](#setup-1) [c](#über-uns) [d](#named) [e](#user-content-named)',
      '[f](#raw) [g](#user-content-raw)',
      '## Setup',
      '## Setup',
      '## Über uns',
      '<a name="named"></a><span id="user-content-raw">r</span>',
      'Text[^1].',
      '[^1]: note',
    ].join('\n\n'),
  )
  const { targets, hrefs } = anchors(out)
  assert.equal(hrefs.length, 9)
  for (const href of hrefs) assert.ok(targets.includes(href), `${href} not in ${targets}`)
  for (const target of targets) assert.match(target, /^user-content-a-(?!user-content-)/)
})

test('the same text in two instances shares no id or name', () => {
  const text = '## Setup\n\n<a name="x"></a><b id="y">b</b>\n\nText[^1].\n\n[^1]: note'
  const first = anchors(html(text, 'one')).targets
  const second = anchors(html(text, 'two')).targets
  assert.equal(first.length, second.length)
  for (const target of first) assert.ok(!second.includes(target), target)
})

test('a "Footnote label" heading does not collide with the footnotes heading', () => {
  const out = html('[a](#footnote-label)\n\n## Footnote label\n\nText[^1].\n\n[^1]: note')
  const { targets } = anchors(out)
  assert.equal(new Set(targets).size, targets.length, `${targets}`)
  // The link reaches the author's heading, and the footnote still points at the hidden one.
  assert.match(out, /<h2 id="user-content-a-footnote-label">Footnote label<\/h2>/)
  const described = /aria-describedby="([^"]*)"/.exec(out)?.[1]
  assert.ok(described)
  assert.match(out, new RegExp(`<h2 class="sr-only" id="${described}">Footnotes</h2>`))
})

test("a heading does not take a footnote's id, nor one a link could not reach", () => {
  assert.deepEqual(slugs('## Fn 1\n\n## Fnref 1\n\nText[^1].\n\n[^1]: note').slice(0, 2), [
    'fn-1-1',
    'fnref-1-1',
  ])
  assert.deepEqual(slugs('## User content policy'), ['policy'])
})

const GH = 'https://github.com'
const refs = (text: string, repo: string | undefined = 'o/r') => html(text, 'a', undefined, repo)
const A = (href: string, label: string) =>
  `<a href="${href}" target="_blank" rel="noreferrer noopener">${label}</a>`

test('#123 links to the Project repo issue, in a new tab', () => {
  assert.equal(refs('see #123 now'), `<p>see ${A(`${GH}/o/r/issues/123`, '#123')} now</p>`)
})

test('owner/repo#123 links to that repo', () => {
  assert.equal(refs('x/y#4'), `<p>${A(`${GH}/x/y/issues/4`, 'x/y#4')}</p>`)
})

test('@user links to the profile', () => {
  assert.equal(refs('hi @octo-cat!'), `<p>hi ${A(`${GH}/octo-cat`, '@octo-cat')}!</p>`)
})

test('references are not linked without a repo', () => {
  for (const repo of [undefined, '', 'not a repo', 'a/b"c']) {
    assert.equal(html('#1 x/y#2 @u', 'a', undefined, repo), '<p>#1 x/y#2 @u</p>')
  }
})

test('references are not linked in code, links or emails', () => {
  assert.equal(refs('`#1 @u`'), '<p><code>#1 @u</code></p>')
  assert.equal(refs('```\n#1 @u\n```'), '<pre><code>#1 @u\n</code></pre>')
  assert.ok(!refs('[#1 @u](https://e.com)').includes('github.com'))
  assert.ok(!refs('<a href="https://e.com">#1 @u</a>').includes('github.com'))
  assert.ok(!refs('<code>#1 @u</code>').includes('github.com'))
  assert.ok(!refs('mail a@b.com or <a@b.com>').includes('github.com'))
  assert.ok(!refs('https://e.com/#1 and abc#1 and a/b/c#1').includes('github.com'))
})

test('a T-number becomes a Task link, which a number inside code or a link does not', () => {
  assert.match(html('See T-42.'), /See <a href="cdeck-task:42">T-42<\/a>\./)
  assert.doesNotMatch(html('`T-42`'), /cdeck-task/)
  assert.doesNotMatch(html('```\nT-42\n```'), /cdeck-task/)
  assert.doesNotMatch(html('[T-42](http://x.y)'), /cdeck-task/)
  assert.doesNotMatch(html('<a href="http://x.y">T-42</a>'), /cdeck-task/)
})

test('a T-number glued to a word, a path or more characters is not a reference', () => {
  for (const text of ['NOT-42', 'a/T-42', 'T-42x', 'T-42-1', 'T-42/fix-it', 'T-', 'T-0', '#T-42', 'x.T-42']) {
    assert.doesNotMatch(html(text), /cdeck-task/, text)
  }
})

test('a T-number before a slash is a reference unless it begins a branch name', () => {
  for (const text of ['T-42/T-43', 'T-42/', 'T-42 / x']) {
    assert.match(html(text), /<a href="cdeck-task:42">T-42<\/a>/, text)
  }
})

test('a link written with the T-number scheme is not kept, and a T-number link opens in place', () => {
  assert.doesNotMatch(html('[x](cdeck-task:5)'), /cdeck-task/)
  assert.doesNotMatch(html('T-42'), /target=/)
  assert.match(html('#42 and T-42', 'a', undefined, 'o/r'), /issues\/42[^>]*>#42<\/a> and <a href="cdeck-task:42">/)
})

test('taskNumberOfHref reads only the link a T-number becomes', () => {
  assert.equal(taskNumberOfHref('cdeck-task:42'), 42)
  assert.equal(taskNumberOfHref('cdeck-task:0'), null)
  assert.equal(taskNumberOfHref('cdeck-task:x'), null)
  assert.equal(taskNumberOfHref('https://x.y/42'), null)
})

/** As read before an approval. */
const shown = (text: string) =>
  html(text, 'a', undefined, 'o/r', concealNothingRemarkPlugins as never)

/** What can be read of it: tags dropped, the few entities here decoded. */
const read = (text: string) =>
  shown(text)
    .replace(/<[^>]*>/g, '')
    .replace(/&#x3C;/g, '<')
    .replace(/&#x26;/g, '&')

test('before an approval, raw HTML shows as written', () => {
  const text = [
    'Plan <!-- inline secret --> here',
    '<!-- block secret -->',
    '<details>\n<summary>More</summary>\nfolded secret\n</details>',
    '- <script>alert(1)</script>\n- a<br>b',
  ].join('\n\n')
  const out = read(text)
  for (const written of [
    '<!-- inline secret -->',
    '<!-- block secret -->',
    '<details>',
    '<summary>More</summary>',
    'folded secret',
    '<script>alert(1)</script>',
    'a<br>b',
  ]) {
    assert.ok(out.includes(written), written)
  }
  assert.doesNotMatch(shown(text), /<details|<script/)
})

test('before an approval, a link shows its address where its text differs, and its title', () => {
  assert.match(
    shown('[https://good.example](https://evil.example)'),
    /good\.example<\/a> \(<code>https:\/\/evil\.example<\/code>\)/,
  )
  assert.match(read('[a](http://x.y "the title")'), /a \(http:\/\/x\.y "the title"\)/)
  assert.match(read('[a][r]\n\n[r]: http://x.y/z'), /a \(http:\/\/x\.y\/z\)/)
  // Where the sanitizer or a missing base drops the link, the address is still there.
  assert.match(read('[a](javascript:alert(1))'), /a \(javascript:alert\(1\)\)/)
  assert.match(read('[T-1](../x#12)'), /T-1 \(\.\.\/x#12\)/)
  for (const same of ['http://x.y', '<a@b.co>', 'www.x.y', 'T-42 and #12']) {
    assert.doesNotMatch(shown(same), /\(/, same)
  }
})

test('before an approval, definitions and images show as written', () => {
  const text = [
    'Text[^used].',
    '[unused]: http://u.example "hidden words"',
    '[^used]: shown note',
    '[^unused]: unused note[^inner]',
    '[^inner]: inner note',
    '[^used]: second note',
    '![alt](http://i.example/c.png "cap") [![b](badge.svg)](http://ci.example)',
  ].join('\n\n')
  const out = read(text)
  for (const written of [
    'Text[^used].',
    '[unused]: http://u.example "hidden words"',
    'shown note',
    '[^unused]: unused note',
    '[^inner]: inner note',
    '[^used]: second note',
    '![alt](http://i.example/c.png "cap")',
    '![b](badge.svg) (http://ci.example)',
  ]) {
    assert.ok(out.includes(written), written)
  }
})

test('before an approval, extra table cells and a fence info string show', () => {
  assert.match(shown('|a|\n|-|\n|1|extra cell|'), /<td>extra cell<\/td>/)
  assert.match(read('```sh and hidden words\nls\n```'), /sh and hidden words/)
  assert.match(read('```rm-everything\nls\n```'), /rm-everything/)
})

test('before an approval, a list keeps the numbers written', () => {
  assert.match(shown('1. a\n7. b'), /<li value="1">a<\/li>\n<li value="7">b<\/li>/)
  assert.doesNotMatch(html('1. a\n7. b'), /value/)
})

test('before an approval, characters that hide or turn text show as their code', () => {
  assert.match(read('[x](http://e.x/a\u202Egpj.exe)'), /a‹U\+202E›gpj\.exe/)
  assert.match(read('a&#x202E;b `c\u200Bd`'), /a‹U\+202E›b c‹U\+200B›d/)
  assert.equal(markUnseen('r\u200Dm \u{E0041}'), 'r‹U+200D›m ‹U+E0041›')
  assert.equal(markUnseen('👩\u200D🍳 é'), '👩\u200D🍳 é')
})

test('says where markdown uses up characters of the text', () => {
  for (const plain of ['Build it?', 'Post it?\n\nOn two\nlines, 2 * 3.']) {
    assert.ok(showsAsWritten(plain), plain)
  }
  for (const changed of ['rm src/*.ts lib/*', 'edit __init__.py', 'a\\*b', '- a', '# a']) {
    assert.ok(!showsAsWritten(changed), changed)
  }
})

test('before an approval, plain lines keep their breaks', () => {
  assert.match(shown('a\nb'), /<p>a<br>\nb<\/p>/)
  assert.match(shown('<!-- a\nb -->'), /a<br>\nb/)
})

test('elsewhere, hidden text stays hidden and no address is added', () => {
  assert.doesNotMatch(html('a <!-- hidden -->'), /hidden/)
  assert.match(html('<details><summary>S</summary>b</details>'), /<details>/)
  assert.doesNotMatch(html('[a](http://x.y)'), /\(/)
})
