import GithubSlugger from 'github-slugger'
import type { Element, ElementContent, Root as HastRoot } from 'hast'
import type {
  Definition,
  Link,
  Nodes as MdastNodes,
  PhrasingContent,
  Root as MdastRoot,
  RootContent,
} from 'mdast'
import { parseEntities } from 'parse-entities'
import rehypeHighlight from 'rehype-highlight'
import rehypeRaw from 'rehype-raw'
import rehypeSanitize, { defaultSchema } from 'rehype-sanitize'
import remarkBreaks from 'remark-breaks'
import remarkGfm from 'remark-gfm'
import remarkParse from 'remark-parse'
import { unified } from 'unified'

// Images are turned into links before the sanitizer runs, so that it also vets their address.
// `visit` is not a dependency: the tree is walked by hand.
function walk(node: HastRoot | Element, visitor: (parent: HastRoot | Element) => void) {
  visitor(node)
  for (const child of node.children) {
    if (child.type === 'element') walk(child, visitor)
  }
}

/** Like `walk`, telling the visitor whether `parent` is inside an `<a>` (or is one). */
function walkWithin(
  node: HastRoot | Element,
  inLink: boolean,
  visitor: (parent: HastRoot | Element, inLink: boolean) => void,
) {
  const within = inLink || (node.type === 'element' && node.tagName === 'a')
  visitor(node, within)
  for (const child of node.children) {
    if (child.type === 'element') walkWithin(child, within, visitor)
  }
}

/**
 * Rehype plugin: replaces every `<img>` with a link to its `src`, labelled with its alt text, or
 * with the address when there is no alt. No image is ever loaded.
 */
export function rehypeImagesToLinks() {
  return (tree: HastRoot) => {
    walkWithin(tree, false, (parent, inLink) => {
      parent.children = parent.children.map((child) => {
        if (child.type !== 'element' || child.tagName !== 'img') return child
        const src = typeof child.properties.src === 'string' ? child.properties.src : ''
        const alt = typeof child.properties.alt === 'string' ? child.properties.alt.trim() : ''
        // A link may not hold a link: inside one, the image is only its text.
        if (inLink) return { type: 'text' as const, value: alt || src }
        return {
          type: 'element' as const,
          tagName: 'a',
          properties: src ? { href: src } : {},
          children: [{ type: 'text' as const, value: alt || src }],
        }
      })
    })
  }
}

/** Rehype plugin: links that leave the page open in a new tab. Footnote links stay in the page. */
export function rehypeOpenLinksInNewTab() {
  return (tree: HastRoot) => {
    walk(tree, (el) => {
      if (!('tagName' in el) || el.tagName !== 'a') return
      const href = el.properties.href
      if (typeof href !== 'string' || href.startsWith('#') || isTaskReference(href)) return
      el.properties.target = '_blank'
      el.properties.rel = ['noreferrer', 'noopener']
    })
  }
}

/**
 * GitHub's subset of HTML (hast-util-sanitize's default schema), with its clobbering: `id`, `name`
 * and the aria references get a prefix, so that raw HTML in an Issue cannot take an id the page
 * uses. `rehypePlugins` makes the prefix the instance's own, so that no other rendered text shares
 * it. The schema has no script, style, iframe, form or event handler, and no `<img>`: images are
 * links by the time it runs. `target` and `rel` are set after it, by cdeck.
 */
export const sanitizeSchema = defaultSchema

/** The sanitizer's own prefix, which an author may have written already. */
const CLOBBER_PREFIX = defaultSchema.clobberPrefix!

/** `value` without the sanitizer's prefix, so that it is not put on twice. */
function unprefixed(value: string): string {
  return value.startsWith(CLOBBER_PREFIX) ? value.slice(CLOBBER_PREFIX.length) : value
}

/** The prefix of every `id` and `name` in the rendered text of one instance. */
function instancePrefix(idPrefix: string): string {
  return `${CLOBBER_PREFIX}${idPrefix}-`
}

/** What a heading says, as its slug sees it: an image says nothing, whatever its alt text. */
function headingText(node: Element): string {
  return node.children
    .map((child) => {
      if (child.type === 'text') return child.value
      if (child.type !== 'element' || child.tagName === 'script' || child.tagName === 'style') {
        return ''
      }
      return headingText(child)
    })
    .join('')
}

/**
 * Rehype plugin, run before the sanitizer and before images become links: gives every heading
 * without an id the slug GitHub would give it, and takes the sanitizer's prefix off ids and names
 * that already have it. A slug never takes a footnote's id, and the hidden heading of the footnotes
 * section gives way to an author's own "Footnote label" heading.
 */
export function rehypeAnchorIds() {
  return (tree: HastRoot) => {
    const slugger = new GithubSlugger()
    const taken = new Set<string>()
    const references: Element[] = []
    let footnotesHeading: Element | undefined
    // A footnote may come after the heading whose slug would be its id.
    const footnoteIds = new Set<string>()
    walk(tree, (el) => {
      if (!('tagName' in el)) return
      const { id } = el.properties
      if (typeof id === 'string' && /^fn(ref)?-/.test(unprefixed(id))) {
        footnoteIds.add(unprefixed(id))
      }
    })
    walk(tree, (el) => {
      if (!('tagName' in el)) return
      const { properties } = el
      if (properties.dataFootnotes !== undefined) {
        footnotesHeading = el.children.find(
          (child): child is Element =>
            child.type === 'element' && child.properties.id === 'footnote-label',
        )
      }
      if (properties.dataFootnoteRef !== undefined) references.push(el)
      if (el === footnotesHeading) return
      for (const key of ['id', 'name'] as const) {
        const value = properties[key]
        if (typeof value === 'string') properties[key] = unprefixed(value)
      }
      for (const key of ['ariaDescribedBy', 'ariaLabelledBy'] as const) {
        const value = properties[key]
        if (Array.isArray(value)) properties[key] = value.map((id) => unprefixed(String(id)))
      }
      if (/^h[1-6]$/.test(el.tagName) && !properties.id) {
        // Raw HTML may put the text on lines of its own; markdown's spaces are part of the slug.
        const text = headingText(el).replace(/^\s*\n\s*|\s*\n\s*$/g, '')
        let slug = slugger.slug(text)
        while (footnoteIds.has(slug)) slug = slugger.slug(text)
        // A link to `#user-content-…` is read without that prefix, so the id must be too.
        if (slug) properties.id = unprefixed(slug)
      }
      for (const value of [properties.id, properties.name]) {
        if (typeof value === 'string') taken.add(value)
      }
    })

    if (!footnotesHeading) return
    let label = 'footnote-label'
    while (taken.has(label)) label = `section-${label}`
    footnotesHeading.properties.id = label
    for (const reference of references) reference.properties.ariaDescribedBy = [label]
  }
}

/**
 * Rehype plugin, run after the sanitizer: points every in-page link (`#x`) at what the sanitizer
 * made of the id or name it targets (`#user-content-<instance>-x`).
 */
export function rehypePrefixFragmentLinks(idPrefix: string) {
  return (tree: HastRoot) => {
    walk(tree, (el) => {
      if (!('tagName' in el) || el.tagName !== 'a') return
      const href = el.properties.href
      if (typeof href !== 'string' || !href.startsWith('#')) return
      el.properties.href = `#${instancePrefix(idPrefix)}${unprefixed(href.slice(1))}`
    })
  }
}

/** Whether `href` is a URL of its own, with a scheme, rather than one relative to a page. */
function isAbsolute(href: string): boolean {
  try {
    new URL(href)
    return true
  } catch {
    return false
  }
}

/** `href` resolved against `baseUrl`, if that gives an http(s) URL; otherwise null. */
function resolveHref(href: string, baseUrl: string | undefined): string | null {
  if (!baseUrl) return null
  try {
    const url = new URL(href, baseUrl)
    return url.protocol === 'http:' || url.protocol === 'https:' ? url.href : null
  } catch {
    return null
  }
}

/**
 * Rehype plugin, run after the sanitizer: resolves relative links (images made links included)
 * against `baseUrl`, as GitHub does against the Issue's page. With no base, or where the result
 * is not http(s), a relative link becomes its label, as plain text. In-page links (`#x`) and
 * absolute links are left alone; the sanitizer has vetted the protocols of the latter.
 */
export function rehypeResolveRelativeLinks(baseUrl?: string) {
  return (tree: HastRoot) => {
    walk(tree, (parent) => {
      parent.children = parent.children.flatMap((child) => {
        if (child.type !== 'element' || child.tagName !== 'a') return [child]
        const href = child.properties.href
        if (typeof href !== 'string' || href.startsWith('#') || isAbsolute(href)) return [child]
        const resolved = resolveHref(href, baseUrl)
        if (resolved === null) return child.children
        child.properties.href = resolved
        return [child]
      }) as typeof parent.children
    })
  }
}

/** A Project's GitHub repo as `owner/name`, which is all that makes a safe part of a URL. */
const REPO = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/

// `owner/repo#123`, `#123` or `@user`, not glued to a word (as in `a@b.com`) or a path.
const REFERENCE =
  /(?<![\w@#/&.-])(?:([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+)#(\d+)(?!\w)|#(\d+)(?!\w)|@([A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38})(?![\w/@]))/g

/**
 * Rehype plugin, run after the sanitizer: links `#123`, `owner/repo#123` and `@user` in text to
 * GitHub, as GitHub does. `#123` is in `repo`, the Project's GitHub repo (`owner/name`); without
 * one, or with one that is not of that form, nothing is linked. Text inside code, `<pre>` or a
 * link is left alone. The links are built here from vetted parts, and so need no sanitizing; the
 * step after this one opens them in a new tab.
 */
export function rehypeLinkReferences(repo?: string) {
  return (tree: HastRoot) => {
    if (!repo || !REPO.test(repo)) return
    const link = (href: string, label: string): Element => ({
      type: 'element',
      tagName: 'a',
      properties: { href },
      children: [{ type: 'text', value: label }],
    })
    const split = (value: string): ElementContent[] | null => {
      const out: ElementContent[] = []
      let last = 0
      for (const match of value.matchAll(REFERENCE)) {
        const [text, otherRepo, otherNumber, number, user] = match
        const href = user
          ? `https://github.com/${user}`
          : `https://github.com/${otherRepo ?? repo}/issues/${otherNumber ?? number}`
        if (match.index > last) out.push({ type: 'text', value: value.slice(last, match.index) })
        out.push(link(href, text))
        last = match.index + text.length
      }
      if (out.length === 0) return null
      if (last < value.length) out.push({ type: 'text', value: value.slice(last) })
      return out
    }
    const visit = (node: HastRoot | Element) => {
      if (node.type === 'element' && ['a', 'code', 'pre'].includes(node.tagName)) return
      node.children = node.children.flatMap((child) => {
        if (child.type === 'element') {
          visit(child)
          return [child]
        }
        return ((child.type === 'text' && split(child.value)) || [child]) as ElementContent[]
      }) as typeof node.children
    }
    visit(tree)
  }
}

/** The scheme of the link a `T-42` becomes, which the renderer turns into a link to the Task. */
const TASK_REFERENCE_SCHEME = 'cdeck-task:'

// `T-42`, not glued to a word or a path (as in `NOT-42` or `a/T-42`) or to more digits or letters,
// and not the beginning of a Worktree's branch name (as in `T-42/fix-it`).
const TASK_NUMBER = /(?<![\w@#/&.-])T-(\d+)(?![\w-]|\/[a-z0-9])/g

/** The Task number of a link made for a `T-42`, or null for any other `href`. */
export function taskNumberOfHref(href: string): number | null {
  if (!href.startsWith(TASK_REFERENCE_SCHEME)) return null
  const number = Number(href.slice(TASK_REFERENCE_SCHEME.length))
  return Number.isSafeInteger(number) && number > 0 ? number : null
}

const isTaskReference = (href: string) => taskNumberOfHref(href) !== null

/**
 * Rehype plugin, run after the sanitizer: marks each `T-42` in text as a link to a Task of cdeck,
 * which the renderer opens, or shows as plain text when no such Task exists. Text inside code,
 * `<pre>` or a link is left alone.
 */
export function rehypeLinkTaskNumbers() {
  return (tree: HastRoot) => {
    const split = (value: string): ElementContent[] | null => {
      const out: ElementContent[] = []
      let last = 0
      for (const match of value.matchAll(TASK_NUMBER)) {
        const number = Number(match[1])
        if (!Number.isSafeInteger(number) || number < 1) continue
        if (match.index > last) out.push({ type: 'text', value: value.slice(last, match.index) })
        out.push({
          type: 'element',
          tagName: 'a',
          properties: { href: `${TASK_REFERENCE_SCHEME}${number}` },
          children: [{ type: 'text', value: match[0] }],
        })
        last = match.index + match[0].length
      }
      if (out.length === 0) return null
      if (last < value.length) out.push({ type: 'text', value: value.slice(last) })
      return out
    }
    const visit = (node: HastRoot | Element) => {
      if (node.type === 'element' && ['a', 'code', 'pre'].includes(node.tagName)) return
      node.children = node.children.flatMap((child) => {
        if (child.type === 'element') {
          visit(child)
          return [child]
        }
        return ((child.type === 'text' && split(child.value)) || [child]) as ElementContent[]
      }) as typeof node.children
    }
    visit(tree)
  }
}

/**
 * Options for remark-rehype. It adds no prefix to footnote ids: the sanitizer prefixes them, with
 * every other id.
 */
export const remarkRehypeOptions = { clobberPrefix: '' }

/**
 * Syntax highlighting, with rehype-highlight's default grammars (lowlight's `common` set), and only
 * for a fence that names a language. No detection, so a block without a language, or with an
 * unknown one, is left as it is.
 */
export const highlightOptions = { detect: false }

/** Built once per module: rehype-highlight creates its lowlight instance when it is attached. */
const highlightBlocks = (rehypeHighlight as unknown as (options: typeof highlightOptions) => (
  tree: HastRoot,
  file: unknown,
) => void)(highlightOptions)

/**
 * `rehype-highlight` flattens a `<code>` to text, which would drop markup the sanitizer kept inside
 * a raw-HTML `<pre><code>`, such as a link. A code element with element children is therefore left
 * alone, by marking it `no-highlight` for the duration of the run.
 */
export function rehypeHighlightCode() {
  return (tree: HastRoot, file: unknown) => {
    const restore: Array<() => void> = []
    const walk = (node: HastRoot | Element) => {
      for (const child of node.children) {
        if (child.type !== 'element') continue
        if (
          child.tagName === 'code' &&
          child.children.some((grandchild) => grandchild.type === 'element')
        ) {
          const before = child.properties.className
          child.properties.className = ['no-highlight']
          restore.push(() => {
            if (before === undefined) delete child.properties.className
            else child.properties.className = before
          })
        }
        walk(child)
      }
    }
    walk(tree)
    try {
      highlightBlocks(tree, file)
    } finally {
      for (const undo of restore) undo()
    }
  }
}

/**
 * The rehype plugins of the markdown renderer, in order. Raw HTML is parsed, then made safe. Highlighting runs after
 * the sanitizer, so that its token spans are kept and everything the author wrote was vetted.
 * `idPrefix` makes ids and names unique to one rendered text, so that several texts on a page do
 * not share them; it must be a valid id fragment (React's useId is). Relative links resolve against
 * `baseUrl` (a Linked Task's Issue URL), or show as plain text without one. `repo` (the Project's
 * GitHub repo) is what `#123` refers to; without it, references are not linked. They are linked
 * after the sanitizer and before links open in a new tab, so that theirs do too.
 */
export function rehypePlugins(idPrefix: string, baseUrl?: string, repo?: string) {
  return [
    rehypeRaw,
    rehypeAnchorIds,
    rehypeImagesToLinks,
    [rehypeSanitize, { ...sanitizeSchema, clobberPrefix: instancePrefix(idPrefix) }],
    [rehypePrefixFragmentLinks, idPrefix],
    [rehypeResolveRelativeLinks, baseUrl],
    [rehypeLinkReferences, repo],
    rehypeLinkTaskNumbers,
    rehypeOpenLinksInNewTab,
    rehypeHighlightCode,
  ] as never
}

/** Single line breaks are kept, as GitHub does in Issues and Comments. */
export const remarkPlugins = [remarkGfm, remarkBreaks]

/**
 * Characters that show nothing or turn the text around them, such as U+202E, which makes an address
 * read backwards. The joiners between letters or emoji are left alone, but not beside ASCII.
 */
const UNSEEN =
  /[\u00AD\u061C\u200B\u200E\u200F\u2028-\u202E\u2060-\u206F\uFEFF\u{E0000}-\u{E007F}]|(?<=[\x21-\x7E])[\u200C\u200D]|[\u200C\u200D](?=[\x21-\x7E])/gu

/** The text with each such character written as its code, `‹U+202E›`. */
export const markUnseen = (text: string) =>
  text.replace(
    UNSEEN,
    (c) => `‹U+${c.codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0')}›`,
  )

/**
 * Remark plugin for text read before an approval: nothing written is dropped or folded. What would
 * not show is written as text instead: raw HTML, a link reference definition, a footnote and its
 * mark, and an image, each as written, and unseen characters by their code. A link is followed by
 * its address where its text is not the address, and by its title; a fence by its info string; a
 * list keeps the numbers written; and a table gets a column for every cell. The characters Markdown
 * itself uses up, such as the stars of `*this*`, are for `showsAsWritten` to tell.
 */
export function remarkConcealNothing() {
  return (tree: MdastRoot, file: { value?: unknown }) => {
    const source = String(file.value)
    const written = ({ position }: MdastNodes): PhrasingContent => ({
      type: 'text',
      value: source.slice(position!.start.offset, position!.end.offset),
    })

    // As mdast-util-to-hast reads them: of two definitions of one label, the first counts.
    const definitions = new Map<string, Definition>()
    const collect = (node: MdastNodes) => {
      if (node.type === 'definition' && !definitions.has(node.identifier)) {
        definitions.set(node.identifier, node)
      }
      if ('children' in node) node.children.forEach(collect)
    }
    collect(tree)

    const addressed = (link: Link): PhrasingContent[] => {
      const label = link.children.map(plain).join('')
      // As autolinks are written: `http://…`, `a@b.c` and `www.…`.
      const same =
        label === link.url ||
        `mailto:${label}` === link.url ||
        (label.startsWith('www.') && `http://${label}` === link.url)
      const value = [same ? '' : link.url, link.title ? `"${link.title}"` : '']
        .filter(Boolean)
        .join(' ')
      if (!value) return [link]
      // As code, so that nothing in the address is taken for a reference and linked.
      return [
        link,
        { type: 'text', value: ' (' },
        { type: 'inlineCode', value },
        { type: 'text', value: ')' },
      ]
    }

    const reveal = (node: RootContent, inFlow: boolean): RootContent[] => {
      const asText = (text: PhrasingContent): RootContent[] =>
        inFlow ? [{ type: 'paragraph', children: [text] }] : [text]
      if (node.type === 'html') return asText({ type: 'text', value: node.value })
      if (
        node.type === 'definition' ||
        node.type === 'image' ||
        node.type === 'imageReference' ||
        node.type === 'footnoteDefinition' ||
        node.type === 'footnoteReference'
      ) {
        return asText(written(node))
      }
      if (node.type === 'code' && node.lang) {
        const value = [node.lang, node.meta].filter(Boolean).join(' ')
        const info: PhrasingContent = { type: 'inlineCode', value }
        return [{ type: 'paragraph', children: [info] }, node]
      }
      if (node.type === 'list' && node.ordered) {
        // Markdown counts on from the first number, whatever the others are.
        for (const item of node.children) {
          const value = String(parseInt(source.slice(item.position!.start.offset), 10))
          item.data = { ...item.data, hProperties: { value } }
        }
      }
      if (node.type === 'table') {
        // GFM drops the cells a row has beyond the header's: give each a column instead.
        const columns = Math.max(...node.children.map((row) => row.children.length))
        const header = node.children[0].children
        while (header.length < columns) header.push({ type: 'tableCell', children: [] })
        node.align = header.map((_, i) => node.align?.[i] ?? null)
      }
      if ('children' in node) revealChildren(node)
      if (node.type === 'link') return addressed(node)
      if (node.type === 'linkReference') {
        const { url, title } = definitions.get(node.identifier)!
        return addressed({ type: 'link', url, title, children: node.children })
      }
      return [node]
    }

    const revealChildren = (parent: Extract<MdastNodes, { children: unknown[] }>) => {
      const inFlow = ['root', 'blockquote', 'listItem'].includes(parent.type)
      parent.children = parent.children.flatMap((child) =>
        reveal(child as RootContent, inFlow),
      ) as typeof parent.children
    }
    revealChildren(tree)

    const mark = (node: MdastNodes) => {
      if ('value' in node) node.value = markUnseen(node.value)
      if ('children' in node) node.children.forEach(mark)
    }
    mark(tree)
  }
}

/**
 * Whether Markdown leaves the text as it was written: paragraphs only, none of whose characters it
 * takes for markup. Where it doesn't, the text as written is worth showing too, before an approval.
 */
export function showsAsWritten(text: string): boolean {
  const same = (node: MdastNodes): boolean => {
    if (node.type === 'text') {
      return node.value === text.slice(node.position!.start.offset, node.position!.end.offset)
    }
    return (node.type === 'root' || node.type === 'paragraph') && node.children.every(same)
  }
  return same(parser.parse(text) as MdastRoot)
}

/** The plugins for text read before an approval. Line breaks are kept in what is revealed too. */
export const concealNothingRemarkPlugins = [remarkGfm, remarkConcealNothing, remarkBreaks]

/**
 * The text of raw HTML: comments dropped, each tag a space, entities decoded. Not trimmed, so that
 * an inline tag such as `<br>` still parts the words around it.
 */
function htmlText(value: string): string {
  const text = value.replace(/<!--[\s\S]*?(-->|$)/g, '').replace(/<[^>]*>/g, ' ')
  return parseEntities(text).replace(/[ \t]+/g, ' ')
}

/** Block nodes: a line break goes between two of them in plain text. */
function plain(node: MdastNodes): string {
  switch (node.type) {
    case 'text':
    case 'inlineCode':
      return node.value
    case 'html':
      return htmlText(node.value)
    case 'definition':
    case 'footnoteDefinition':
    case 'yaml':
      return ''
    case 'break':
      return '\n'
    case 'thematicBreak':
      return ''
    case 'image':
      return node.alt ?? ''
    case 'imageReference':
      return node.alt ?? ''
    case 'footnoteReference':
      return ''
    case 'code':
      return node.value
    case 'tableCell':
      return node.children.map(plain).join('')
    case 'tableRow':
      return node.children.map(plain).filter(Boolean).join(' ')
    case 'table':
      return node.children.map(plain).join('\n')
    case 'listItem':
    case 'paragraph':
    case 'heading':
    case 'blockquote':
    case 'list':
    case 'root': {
      const parts = node.children.map(plain)
      if (node.type === 'paragraph' || node.type === 'heading') {
        return parts.join('').replace(/[ \t]{2,}/g, ' ').trim()
      }
      return parts
        .map((part) => part.trim())
        .filter((part) => part !== '')
        .join('\n')
    }
    default:
      return 'children' in node ? (node.children as MdastNodes[]).map(plain).join('') : ''
  }
}

const parser = unified().use(remarkParse).use(remarkGfm)

/**
 * A markdown text as plain text, with its markers dropped: for a Card's preview, which clamps it
 * to two lines. Blocks are on lines of their own.
 */
export function flattenMarkdown(text: string): string {
  const tree = parser.parse(text) as MdastRoot
  return plain(tree).trim()
}
