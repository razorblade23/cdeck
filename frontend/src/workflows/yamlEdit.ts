/**
 * Edits to a Workflow file's text: text and edits in, text out. Only the stretches of the source
 * an edit is about are written anew, so that everything else stays as you wrote it, byte for byte.
 *
 * Every change is read back before it is given: where it would not read as what was meant, or
 * would lose a comment, it is refused, and the YAML view is where to make it.
 */
import {
  type Document,
  isAlias,
  isMap,
  isNode,
  isScalar,
  isSeq,
  Parser,
  parseDocument,
  Scalar,
  visit,
} from 'yaml'
import type { Path, PathKey } from './stepTree'

export type { Path }

export type Value = string | number | boolean | Value[] | { [key: string]: Value }

export type Edit =
  /**
   * Make what is at `path` be `value`, adding the keys that are missing on the way. With `block`,
   * a key added to an empty `{}` makes it a block mapping.
   */
  | { op: 'set'; path: Path; value: Value; block?: boolean }
  /**
   * Add an item to the list at `path`, at `index` or else last, making the list if absent. With
   * `block`, an item added to an empty `[]` makes it a block list.
   */
  | { op: 'insert'; path: Path; value: Value; index?: number; block?: boolean }
  /** Change places between the list item at `path` and the one before or after it. */
  | { op: 'move'; path: Path; by: -1 | 1 }
  /** Take out the key or list item at `path`, if there is one. */
  | { op: 'remove'; path: Path }
  /** Give the mapping key at `path` another name. */
  | { op: 'rename'; path: Path; to: string }

export type EditResult = { text: string; reason: null } | { text: null; reason: string }

const ANCHORED = 'An anchor or alias has a part in this, so edit it in the YAML view.'
const UNSAFE = "This can't be changed here without harm to the file, so edit it in the YAML view."

/** Why an edit isn't made; the message is for you. */
class Refused extends Error {}

/** The text with the edits made one after another, or why not all of them can be. */
export function editYaml(text: string, ...edits: Edit[]): EditResult {
  try {
    return { text: edits.reduce(apply, text), reason: null }
  } catch (error) {
    if (error instanceof Refused) return { text: null, reason: error.message }
    if (error instanceof RangeError || error instanceof TypeError) {
      return { text: null, reason: UNSAFE }
    }
    throw error
  }
}

/** Why what is at `path` can't be edited here, or null where it can. */
export function whyNotEditable(text: string, path: Path): string | null {
  try {
    const found = locate(read(text), path)
    return found.anchored || (found.node && holdsAnchor(found.node)) ? ANCHORED : null
  } catch (error) {
    if (error instanceof Refused) return error.message
    throw error
  }
}

// Reading.

type Ranged = { range: [number, number, number] }
type SourceToken = { type: string; offset: number }
type PairLike = {
  key: unknown
  value: unknown
  srcToken?: { sep?: SourceToken[] }
}
type CollectionNode = {
  flow?: boolean
  range: [number, number, number]
  items: unknown[]
  srcToken?: { items: { start: SourceToken[] }[] }
}

function read(text: string): Document {
  // The `core` schema as the tree reads it: only `true` and `false` are booleans.
  const document = parseDocument(text, { schema: 'core', keepSourceTokens: true })
  if (document.errors.length > 0) {
    throw new Refused("The file can't be read as YAML, so edit it in the YAML view.")
  }
  return document
}

type Hop = {
  /** What holds this, and which of its items it is. */
  holder: CollectionNode
  index: number
}

type Location = {
  /** What is at the path, or null where nothing is. */
  node: unknown
  /** Whether an anchor or alias stands on the way, the node itself included. */
  anchored: boolean
  /** The holders gone through, the last holding the node. */
  hops: Hop[]
}

const keyOf = (pair: PairLike) => (isScalar(pair.key) ? pair.key.value : undefined)

function indexIn(node: unknown, part: PathKey): number {
  if (isSeq(node)) {
    return typeof part === 'number' && part >= 0 && part < node.items.length ? part : -1
  }
  const pairs = (node as unknown as CollectionNode).items as PairLike[]
  const exact = pairs.findIndex((pair) => keyOf(pair) === part)
  return exact >= 0 ? exact : pairs.findIndex((pair) => String(keyOf(pair)) === String(part))
}

const hasAnchor = (node: unknown) => isAlias(node) || Boolean((node as { anchor?: string })?.anchor)

function holdsAnchor(node: unknown): boolean {
  if (hasAnchor(node)) return true
  let found = false
  if (isNode(node)) {
    visit(node, {
      Node(_, child) {
        if (hasAnchor(child)) found = true
      },
      Alias() {
        found = true
      },
    })
  }
  return found
}

/** Follows the path as far as the file goes. */
function locate(document: Document, path: Path): Location & { missing: Path } {
  let node: unknown = document.contents
  let anchored = hasAnchor(node)
  const hops: Hop[] = []
  for (const [depth, part] of path.entries()) {
    if (isAlias(node)) node = node.resolve(document)
    if (!isMap(node) && !isSeq(node)) {
      return { node, anchored, hops, missing: path.slice(depth) }
    }
    const index = indexIn(node, part)
    if (index < 0) return { node, anchored, hops, missing: path.slice(depth) }
    const holder = node as unknown as CollectionNode
    hops.push({ holder, index })
    const item = holder.items[index]
    if (isMap(node)) {
      const pair = item as PairLike
      anchored ||= hasAnchor(pair.key)
      node = pair.value
    } else node = item
    anchored ||= hasAnchor(node)
  }
  return { node, anchored, hops, missing: [] }
}

/** The comments of the text, each with where it begins. */
function comments(text: string): { offset: number; source: string }[] {
  const found: { offset: number; source: string }[] = []
  const walk = (token: unknown) => {
    if (typeof token !== 'object' || token === null) return
    const { type, offset, source } = token as { type?: string; offset: number; source: string }
    if (type === 'comment') found.push({ offset, source })
    else Object.values(token).forEach(walk)
  }
  for (const token of new Parser().parse(text)) walk(token)
  return found.sort((a, b) => a.offset - b.offset)
}

/** The comments written between two offsets of the text. */
export const commentsIn = (text: string, from: number, to: number) =>
  comments(text)
    .filter((c) => c.offset >= from && c.offset < to)
    .map((c) => c.source)

// Where things stand in the text.

const lineStart = (text: string, at: number) => text.lastIndexOf('\n', at - 1) + 1
const lineEnd = (text: string, at: number) => {
  const found = text.indexOf('\n', at)
  return found < 0 ? text.length : found
}
const column = (text: string, at: number) => at - lineStart(text, at)
const beginsLine = (text: string, at: number) => text.slice(lineStart(text, at), at).trim() === ''
const splice = (text: string, from: number, to: number, written: string) =>
  text.slice(0, from) + written + text.slice(to)

const isBlockScalar = (node: unknown): node is Scalar & Ranged =>
  isScalar(node) && (node.type === Scalar.BLOCK_LITERAL || node.type === Scalar.BLOCK_FOLDED)

/** Whether nothing at all is written for a value. */
const isUnwritten = (node: unknown) =>
  !node || (isScalar(node) && node.value === null && node.range![0] === node.range![1])

/** Where the `:` or `-` stands that a value of `holder` follows. */
function indicator(holder: CollectionNode, index: number): number {
  const item = holder.items[index]
  if (isNode(item) || item === null) {
    const dashes = holder.srcToken!.items.flatMap((i) =>
      i.start.filter((t) => t.type === 'seq-item-ind'),
    )
    return dashes[index].offset
  }
  const colon = (item as PairLike).srcToken?.sep?.find((t) => t.type === 'map-value-ind')
  if (!colon) throw new Refused(UNSAFE)
  return colon.offset
}

/** Where the item of a collection begins: its key, its `-`, or in `[]` its value. */
function itemStart(holder: CollectionNode, index: number): number {
  const item = holder.items[index]
  if (!isNode(item)) return ((item as PairLike).key as Ranged).range[0]
  return holder.flow ? (item as unknown as Ranged).range[0] : indicator(holder, index)
}

/** Where the last of what is written of the item ends, leaving out what follows it on its line. */
function itemEnd(text: string, holder: CollectionNode, index: number): number {
  const item = holder.items[index]
  const value = isNode(item) ? item : (item as PairLike).value
  if (!isUnwritten(value)) return nodeEnd(text, value)
  if (isNode(item)) return indicator(holder, index) + 1
  const key = (item as PairLike).key as Ranged
  const colon = (item as PairLike).srcToken?.sep?.find((t) => t.type === 'map-value-ind')
  return colon ? colon.offset + 1 : key.range[1]
}

function nodeEnd(text: string, node: unknown): number {
  const [start, end] = (node as Ranged).range
  if (isMap(node) || isSeq(node)) {
    const holder = node as unknown as CollectionNode
    return holder.flow ? end : itemEnd(text, holder, holder.items.length - 1)
  }
  if (!isBlockScalar(node)) return end
  // Blank lines a `+` keeps are part of the value.
  if (/^[|>]\d?\+/.test(text.slice(start))) return end - 1
  let last = end
  while (last > start && /\s/.test(text[last - 1])) last--
  return last
}

// Writing values.

// What PyYAML, which reads the file for cdeck, takes a plain scalar to be other than text.
const NOT_TEXT = [
  /^(?:~|null|Null|NULL)$/,
  /^(?:true|false|True|False|TRUE|FALSE)$/,
  /^[-+]?(?:0b[0-1_]+|0[0-7_]+|0|[1-9][0-9_]*|0x[0-9a-fA-F_]+|[1-9][0-9_]*(?::[0-5]?[0-9])+)$/,
  /^[-+]?[0-9][0-9_]*\.[0-9_]*(?:[eE][-+][0-9]+)?$/,
  /^\.[0-9][0-9_]*(?:[eE][-+][0-9]+)?$/,
  /^[-+]?[0-9][0-9_]*(?::[0-5]?[0-9])+\.[0-9_]*$/,
  /^[-+]?\.(?:inf|Inf|INF)$/,
  /^\.(?:nan|NaN|NAN)$/,
  /^\d{4}-\d\d-\d\d$/,
  /^\d{4}-\d\d?-\d\d?(?:[Tt]|[ \t]+)\d\d?:\d\d:\d\d(?:\.\d*)?(?:[ \t]*(?:Z|[-+]\d\d?(?::\d\d)?))?$/,
  /^(?:<<|=)$/,
]

// eslint-disable-next-line no-control-regex
const UNPRINTABLE = /[\u0000-\u001f\u007f-\u009f\u2028\u2029\ufeff]/

function isPlainSafe(value: string, flow: boolean): boolean {
  if (value === '' || value !== value.trim() || UNPRINTABLE.test(value)) return false
  if (NOT_TEXT.some((pattern) => pattern.test(value))) return false
  if (/^[!&*|>'"%@`#,[\]{}]|^[-?:](?:\s|$)/.test(value)) return false
  if (flow && /[,?:[\]{}]/.test(value)) return false
  const document = parseDocument(flow ? `[${value}]` : `k: ${value}`, { schema: 'core' })
  if (document.errors.length > 0) return false
  const read = document.getIn([flow ? 0 : 'k'], true)
  return isScalar(read) && read.value === value && read.type === Scalar.PLAIN
}

const doubleQuoted = (value: string) =>
  JSON.stringify(value).replace(
    /[\u007f-\u009f\u2028\u2029\ufeff]/g,
    (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, '0')}`,
  )

/** A single value on one line, in the quoting `like` had where it can be. */
function inlineScalar(value: Value, flow: boolean, like?: Scalar.Type): string {
  if (typeof value !== 'string') return String(value)
  if (like === Scalar.QUOTE_DOUBLE) return doubleQuoted(value)
  if (like === Scalar.QUOTE_SINGLE && !UNPRINTABLE.test(value)) {
    return `'${value.replaceAll("'", "''")}'`
  }
  return isPlainSafe(value, flow) ? value : doubleQuoted(value)
}

/** A value as it stands inside `[]` or `{}`, or on the line of its key. */
function inline(value: Value, flow: boolean, like?: Scalar.Type): string {
  if (Array.isArray(value)) return `[${value.map((item) => inline(item, true)).join(', ')}]`
  if (typeof value !== 'object') return inlineScalar(value, flow, like)
  const pairs = Object.entries(value).map(
    ([key, item]) => `${inlineScalar(key, true)}: ${inline(item, true)}`,
  )
  return pairs.length ? `{ ${pairs.join(', ')} }` : '{}'
}

/** Whether text can be written as a block, which a first line that is indented can't. */
const canBlock = (value: string) =>
  !/^\n*[ \t]|^\n*$/.test(value) &&
  // eslint-disable-next-line no-control-regex
  !/[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u2028\u2029\ufeff]/.test(value)

const FOLD_AT = 100

/** One line of folded text broken at single spaces, to keep within the width. */
function wrap(line: string, width: number): string[] {
  const lines: string[] = []
  let rest = line
  while (rest.length > width) {
    const breaks = [...rest.matchAll(/(?<=\S) (?=\S)/g)].map((m) => m.index)
    const at = breaks.findLast((i) => i <= width) ?? breaks[0]
    if (at === undefined) break
    lines.push(rest.slice(0, at))
    rest = rest.slice(at + 1)
  }
  return [...lines, rest]
}

/** The lines of a folded block that read as `body`, or null where only a literal one can. */
function folded(body: string, width: number): string[] | null {
  const lines: string[] = []
  let blank = 0
  for (const line of body.split('\n')) {
    if (/^[ \t]/.test(line)) return null
    if (line === '') {
      blank++
      continue
    }
    // In a folded block it takes an empty line to end one.
    lines.push(...Array<string>(lines.length ? blank + 1 : blank).fill(''), ...wrap(line, width))
    blank = 0
  }
  return lines
}

/** A block scalar's header, such as `|-`, and its lines each after a newline. */
function block(value: string, indent: number, fold = false): { header: string; body: string } {
  const body = value.replace(/\n+$/, '')
  const ends = value.length - body.length
  const asFolded = fold ? folded(body, FOLD_AT - indent) : null
  const lines = asFolded ?? body.split('\n')
  if (ends > 1) lines.push(...Array<string>(ends - 1).fill(''))
  return {
    header: (asFolded ? '>' : '|') + (ends === 0 ? '-' : ends === 1 ? '' : '+'),
    body: lines.map((line) => `\n${line && ' '.repeat(indent) + line}`).join(''),
  }
}

/** What goes after a `key:` or `-` at `indent`: the rest of its line, and the lines below. */
function after(value: Value, indent: number): { head: string; below: string } {
  if (typeof value === 'string' && value.includes('\n') && canBlock(value)) {
    const { header, body } = block(value, indent + 2)
    return { head: ` ${header}`, below: body }
  }
  const isList = Array.isArray(value)
  const nested =
    typeof value === 'object' &&
    (isList ? value.some((item) => typeof item === 'object') : Object.keys(value).length > 0)
  if (!nested) return { head: ` ${inline(value, false)}`, below: '' }
  const entries = isList
    ? value.map((item) => listItem(item, indent + 2))
    : Object.entries(value as Record<string, Value>).map(([key, item]) =>
        entry(key, item, indent + 2),
      )
  return { head: '', below: entries.map((e) => `\n${' '.repeat(indent + 2)}${e}`).join('') }
}

/** `key: value` of a block mapping whose keys stand at `indent`, without that of its first line. */
function entry(key: string, value: Value, indent: number): string {
  const { head, below } = after(value, indent)
  return `${inlineScalar(key, false)}:${head}${below}`
}

/** `- value` of a block list whose dashes stand at `indent`, without that of its first line. */
function listItem(value: Value, indent: number): string {
  if (typeof value === 'object' && !Array.isArray(value) && Object.keys(value).length > 0) {
    const pairs = Object.entries(value).map(([key, item]) => entry(key, item, indent + 2))
    return `- ${pairs.join(`\n${' '.repeat(indent + 2)}`)}`
  }
  const { head, below } = after(value, indent)
  return `-${head}${below}`
}

// The changes.

/**
 * Splice in what has been written. The empty lines a `|+` block ends with are all those up to what
 * follows it, so where `written` ends with some, they take the place of the ones that stood there.
 */
function spliceBlock(text: string, from: number, to: number, written: string): string {
  let rest = text.slice(to)
  if (written.endsWith('\n')) rest = rest.replace(/^([^\n]*)(?:\n[ \t]*(?=\n))+/, '$1')
  return text.slice(0, from) + written + rest
}

/** Write a value where a key or `-` has none. */
function fill(text: string, at: number, indent: number, value: Value, flow: boolean): string {
  if (flow) return splice(text, at + 1, at + 1, ` ${inline(value, true)}`)
  const { head, below } = after(value, indent)
  const end = lineEnd(text, at)
  return splice(spliceBlock(text, end, end, below), at + 1, at + 1, head)
}

/** Write another value in the place of one that is written. */
function overwrite(
  text: string,
  node: unknown,
  indent: number,
  value: Value,
  flow: boolean,
): string {
  const [start, rangeEnd] = (node as Ranged).range
  const end = nodeEnd(text, node)
  const type = isScalar(node) ? (node.type ?? undefined) : undefined
  const asText = typeof value === 'string' ? value : null
  if (isBlockScalar(node)) {
    // What follows the header on its line, such as a comment.
    const rest = text.slice(start, lineEnd(text, start)).replace(/^[|>][-+0-9]*/, '')
    if (asText === null || !canBlock(asText)) {
      return splice(text, start, end, inline(value, flow) + rest)
    }
    const first = text.slice(lineEnd(text, start), rangeEnd).match(/^( *)\S/m)
    const { header, body } = block(
      asText,
      first ? first[1].length : indent + 2,
      type === Scalar.BLOCK_FOLDED,
    )
    const last = end === text.length && asText.endsWith('\n') ? '\n' : ''
    return spliceBlock(text, start, end, header + rest + body + last)
  }
  if (!flow && asText?.includes('\n') && canBlock(asText) && !isMap(node) && !isSeq(node)) {
    const { header, body } = block(asText, indent + 2)
    const line = header + text.slice(end, lineEnd(text, end))
    return spliceBlock(text, start, lineEnd(text, end), line + body)
  }
  const kept = commentsIn(text, start, end)
  const written = splice(text, start, end, inline(value, flow, type))
  if (kept.length === 0) return written
  const at = lineEnd(written, start)
  return splice(written, at, at, kept.map((c) => `\n${' '.repeat(indent)}${c}`).join(''))
}

/** The keys of a Workflow file, in the order the format has them. */
const FILE_KEYS = [
  'version',
  'name',
  'description',
  'agent',
  'projects',
  'trigger',
  'grants',
  'mcp_servers',
  'steps',
]

/**
 * Where among the file's own keys a new one goes: after the last that comes before it in the
 * format, or else before the first that comes after it.
 */
function filePlace(holder: CollectionNode, key: string): { index: number; follow: boolean } {
  const rank = FILE_KEYS.indexOf(key)
  const ranks = (holder.items as PairLike[]).map((pair) => FILE_KEYS.indexOf(String(keyOf(pair))))
  if (rank >= 0) {
    const before = ranks.findLastIndex((other) => other >= 0 && other < rank)
    if (before >= 0) return { index: before + 1, follow: true }
    const later = ranks.findIndex((other) => other > rank)
    if (later >= 0) return { index: later, follow: false }
  }
  return { index: holder.items.length, follow: false }
}

const isComment = (line: string) => line.trim().startsWith('#')

/**
 * Whether a line is a comment about an item that stands at `indent` below it. One indented further
 * is not: it ends what is above, as the last line of a block does that begins with `#`.
 */
const isCommentAbove = (line: string, indent: number) =>
  isComment(line) && line.indexOf('#') <= indent

/**
 * Add an item, `key: value` or a value of a list, to a mapping or list that is written. It goes
 * before the item at `index`, or with `follow` right after the one before that.
 */
function add(
  text: string,
  holder: CollectionNode,
  index: number,
  key: string | null,
  value: Value,
  follow = false,
) {
  const count = holder.items.length
  if (holder.flow) {
    const written =
      key === null ? inline(value, true) : `${inlineScalar(key, true)}: ${inline(value, true)}`
    if (count === 0) {
      const open = holder.range[0] + 1
      return splice(text, open, open, key === null ? written : ` ${written} `)
    }
    if (index < count) {
      const at = itemStart(holder, index)
      return splice(text, at, at, `${written}, `)
    }
    const at = itemEnd(text, holder, count - 1)
    return splice(text, at, at, `, ${written}`)
  }
  const indent = column(text, itemStart(holder, 0))
  const written =
    ' '.repeat(indent) + (key === null ? listItem(value, indent) : entry(key, value, indent))
  if (index < count && !follow) {
    let at = lineStart(text, itemStart(holder, index))
    // Comment lines above an item are about it, so the new one goes above them.
    while (at > 0 && isCommentAbove(text.slice(lineStart(text, at - 1), at - 1), indent)) {
      at = lineStart(text, at - 1)
    }
    return splice(text, at, at, `${written}\n`)
  }
  const at = lineEnd(text, itemEnd(text, holder, (follow ? index : count) - 1))
  return spliceBlock(text, at, at, `\n${written}`)
}

/** Whether a collection is an empty `[]` or `{}` that can be written as a block where it is. */
const canUnfold = (holder: CollectionNode, hops: Hop[]) =>
  holder.flow && holder.items.length === 0 && !hops.some((hop) => hop.holder.flow)

/**
 * Write an empty `[]` or `{}` as a block holding one entry, which `written` gives for the column it
 * is to stand at. `hops` lead to the collection.
 */
function unfold(
  text: string,
  hops: Hop[],
  holder: CollectionNode,
  written: (indent: number) => string,
): string {
  const parent = hops.at(-1)
  if (!parent) throw new Refused(UNSAFE)
  const [open, close] = holder.range
  const alone = beginsLine(text, open)
  const indent = alone
    ? column(text, open)
    : column(text, itemStart(parent.holder, parent.index)) + 2
  const lines = [...commentsIn(text, open, close), written(indent)]
    .map((line) => `\n${' '.repeat(indent)}${line}`)
    .join('')
  if (alone) return spliceBlock(text, lineStart(text, open), close, lines.slice(1))
  let from = open
  while (text[from - 1] === ' ') from--
  const cleared = splice(text, from, close, '')
  const end = lineEnd(cleared, from)
  return spliceBlock(cleared, end, end, lines)
}

/** Take an item out of its mapping or list, keeping the comments that were with it. */
function takeOut(text: string, hops: Hop[]): string {
  const { holder, index } = hops.at(-1)!
  const count = holder.items.length
  const empty = isMap(holder) ? '{}' : '[]'
  if (holder.flow) {
    if (count === 1) {
      const [open, close] = [holder.range[0] + 1, holder.range[1] - 1]
      const kept = commentsIn(text, open, close)
      return splice(text, open, close, kept.map((c) => ` ${c}\n`).join(''))
    }
    const [from, to] =
      index < count - 1
        ? [itemStart(holder, index), itemStart(holder, index + 1)]
        : [itemEnd(text, holder, index - 1), itemEnd(text, holder, index)]
    let kept = commentsIn(text, from, to)
      .map((c) => `${c}\n${' '.repeat(column(text, to))}`)
      .join('')
    // A `#` begins a comment only after a space.
    if (kept && !/\s/.test(text[from - 1])) kept = ` ${kept}`
    return splice(text, from, to, kept)
  }
  const from = itemStart(holder, index)
  if (count === 1) {
    const end = lineEnd(text, itemEnd(text, holder, index))
    const parent = hops.at(-2)
    const at = parent ? indicator(parent.holder, parent.index) + 1 : from
    const kept = commentsIn(text, at, end)
    const indent = ' '.repeat(column(text, from))
    return splice(
      text,
      at,
      end,
      (parent ? ' ' : '') + empty + kept.map((c) => `\n${indent}${c}`).join(''),
    )
  }
  const indent = ' '.repeat(column(text, from))
  if (!beginsLine(text, from)) {
    // The first key on a `- ` line: the next takes its place there.
    const to = itemStart(holder, index + 1)
    const kept = commentsIn(text, from, to)
    return splice(text, from, to, kept.map((c) => `${c}\n${indent}`).join(''))
  }
  const end = lineEnd(text, itemEnd(text, holder, index))
  const kept = commentsIn(text, from, end)
  return splice(
    text,
    lineStart(text, from),
    end + 1,
    kept.map((c) => `${indent}${c}\n`).join(''),
  )
}

/**
 * The lines of an item of a block list, those of its comments included: the ones directly above
 * it, and those indented under it after it.
 */
function itemLines(text: string, holder: CollectionNode, index: number): [number, number] {
  const dash = itemStart(holder, index)
  if (!beginsLine(text, dash)) throw new Refused(UNSAFE)
  const indent = column(text, dash)
  let from = lineStart(text, dash)
  while (from > 0) {
    const above = lineStart(text, from - 1)
    if (!isCommentAbove(text.slice(above, from - 1), indent)) break
    from = above
  }
  let to = lineEnd(text, itemEnd(text, holder, index))
  for (let next = to; next < text.length; ) {
    const end = lineEnd(text, next + 1)
    const line = text.slice(next + 1, end)
    if (line.trim() !== '') {
      if (!isComment(line) || line.indexOf('#') <= indent) break
      to = end
    }
    next = end
  }
  return [from, to]
}

/** Change places between two items next to one another, leaving what is between them. */
function swap(text: string, holder: CollectionNode, first: number): string {
  const [one, other] = [first, first + 1].map((index): [number, number] => {
    if (!holder.flow) return itemLines(text, holder, index)
    return [itemStart(holder, index), itemEnd(text, holder, index)]
  })
  // In `[]` there is no telling which item a comment is about.
  const [open, close] = holder.range
  if (holder.flow && commentsIn(text, open, close).length > 0) throw new Refused(UNSAFE)
  if (one[1] > other[0]) throw new Refused(UNSAFE)
  return (
    text.slice(0, one[0]) +
    text.slice(...other) +
    text.slice(one[1], other[0]) +
    text.slice(...one) +
    text.slice(other[1])
  )
}

function move(text: string, path: Path, by: -1 | 1): string {
  const found = locate(read(text), path)
  const last = found.hops.at(-1)
  if (found.missing.length > 0 || !last || !isSeq(last.holder)) throw new Refused(UNSAFE)
  const { holder, index } = last
  const other = index + by
  if (other < 0 || other >= holder.items.length) return text
  if (found.anchored || [index, other].some((i) => holdsAnchor(holder.items[i]))) {
    throw new Refused(ANCHORED)
  }
  return checked(text, swap(text, holder, Math.min(index, other)), (whole) => {
    const list = at(whole, path.slice(0, -1)) as unknown as unknown[]
    ;[list[index], list[other]] = [list[other], list[index]]
  })
}

// Making the edits.

/** The value as it is read, with nothing shared between its parts. */
const plain = (document: Document): unknown =>
  JSON.parse(JSON.stringify(document.toJS() ?? null))

const same = (a: unknown, b: unknown): boolean => {
  if (a === b) return true
  if (typeof a !== 'object' || typeof b !== 'object' || a === null || b === null) return false
  if (Array.isArray(a) !== Array.isArray(b)) return false
  const [one, other] = [a as Record<string, unknown>, b as Record<string, unknown>]
  const keys = Object.keys(one)
  return (
    keys.length === Object.keys(other).length &&
    keys.every((key) => key in other && same(one[key], other[key]))
  )
}

/** A mapping or list of the value read: a list takes its places as keys. */
type Holder = Record<string, unknown>

/** Give `changed` back, once it reads as the text did with `meant` done to it. */
function checked(text: string, changed: string, meant: (value: Holder) => void): string {
  const expected = plain(read(text)) as Holder
  meant(expected)
  const document = parseDocument(changed, { schema: 'core' })
  if (document.errors.length > 0 || !same(plain(document), expected)) throw new Refused(UNSAFE)
  const left = comments(changed).map((c) => c.source.trimEnd())
  for (const comment of comments(text)) {
    const found = left.indexOf(comment.source.trimEnd())
    if (found < 0) throw new Refused(UNSAFE)
    left.splice(found, 1)
  }
  return changed
}

const at = (value: Holder, path: Path): Holder =>
  path.reduce<Holder>((node, part) => node[String(part)] as Holder, value)

const nest = (path: Path, value: Value): Value =>
  path.reduceRight<Value>((inner, part) => {
    if (typeof part !== 'string') throw new Refused(UNSAFE)
    return { [part]: inner }
  }, value)

const indentOf = (text: string, hops: Hop[]) => {
  const last = hops.at(-1)
  return last ? column(text, itemStart(last.holder, last.index)) : 0
}

function apply(text: string, edit: Edit): string {
  switch (edit.op) {
    case 'set':
      return set(text, edit.path, edit.value, edit.block)
    case 'insert':
      return insert(text, edit.path, edit.value, edit.index, edit.block)
    case 'move':
      return move(text, edit.path, edit.by)
    case 'remove':
      return remove(text, edit.path)
    case 'rename':
      return rename(text, edit.path, edit.to)
  }
}

function set(text: string, path: Path, value: Value, block?: boolean): string {
  if (path.length === 0) throw new Refused(UNSAFE)
  const document = read(text)
  const found = locate(document, path)
  const { node, hops, missing } = found
  const flow = hops.some((hop) => hop.holder.flow)

  if (missing.length > 0 && isMap(node)) {
    if (found.anchored) throw new Refused(ANCHORED)
    const [key, ...rest] = missing
    const added = nest(rest, value)
    const holder = node as unknown as CollectionNode
    const place =
      hops.length === 0
        ? filePlace(holder, String(key))
        : { index: holder.items.length, follow: false }
    const changed =
      block && canUnfold(holder, hops)
        ? unfold(text, hops, holder, (indent) => entry(String(key), added, indent))
        : add(text, holder, place.index, String(key), added, place.follow)
    return checked(text, changed, (whole) => {
      at(whole, path.slice(0, hops.length))[String(key)] = added
    })
  }

  const empty = isUnwritten(node) || (isScalar(node) && node.value === null)
  // Deeper than the file goes, there is only room where nothing is written yet.
  if (missing.length > 0 && !empty) throw new Refused(found.anchored ? ANCHORED : UNSAFE)
  const written = nest(missing, value)
  const target = path.slice(0, path.length - missing.length)
  const current = isNode(node) ? JSON.parse(JSON.stringify(node.toJS(document))) : null
  if (missing.length === 0 && same(current, value)) return text
  if (found.anchored) throw new Refused(ANCHORED)

  if (isSeq(node) && Array.isArray(value)) return setList(text, target, current, value)
  if (isMap(node) && typeof value === 'object' && !Array.isArray(value)) {
    return setMapping(text, target, current, value)
  }
  if (node && holdsAnchor(node)) throw new Refused(ANCHORED)
  if (hops.length === 0) throw new Refused(UNSAFE)

  const { holder, index } = hops.at(-1)!
  const indent = indentOf(text, hops)
  let changed: string
  if (empty) {
    // A written `~` or `null` makes way first.
    let cleared = text
    if (!isUnwritten(node)) {
      const [start, end] = (node as Ranged).range
      let from = start
      while (text[from - 1] === ' ') from--
      cleared = splice(text, from, end, '')
    }
    changed = fill(cleared, indicator(holder, index), indent, written, flow)
  } else {
    changed = overwrite(text, node, indent, written, flow)
  }
  return checked(text, changed, (whole) => {
    at(whole, target.slice(0, -1))[String(target.at(-1))] = written
  })
}

/** Which items of `from` and `to` are the same ones, as pairs of places: the longest such run. */
function kept(from: unknown[], to: unknown[]): [number, number][] {
  const length = from.map(() => to.map(() => 0))
  const best = (i: number, j: number) => length[i]?.[j] ?? 0
  for (let i = from.length - 1; i >= 0; i--) {
    for (let j = to.length - 1; j >= 0; j--) {
      length[i][j] = same(from[i], to[j])
        ? best(i + 1, j + 1) + 1
        : Math.max(best(i + 1, j), best(i, j + 1))
    }
  }
  const pairs: [number, number][] = []
  for (let i = 0, j = 0; i < from.length && j < to.length; ) {
    if (same(from[i], to[j])) pairs.push([i++, j++])
    else if (best(i + 1, j) >= best(i, j + 1)) i++
    else j++
  }
  return pairs
}

/** Change a list item by item, so that those that stay keep their lines and comments. */
function setList(text: string, path: Path, from: unknown[], to: Value[]): string {
  let changed = text
  let place = 0
  let [i, j] = [0, 0]
  for (const [nextI, nextJ] of [...kept(from, to), [from.length, to.length]]) {
    const [gone, come] = [nextI - i, nextJ - j]
    for (let k = 0; k < Math.max(gone, come); k++) {
      if (k >= come) changed = remove(changed, [...path, place])
      else if (k >= gone) changed = insert(changed, path, to[j + k], place++)
      else changed = set(changed, [...path, place++], to[j + k])
    }
    place++
    ;[i, j] = [nextI + 1, nextJ + 1]
  }
  return changed
}

function setMapping(
  text: string,
  path: Path,
  from: Record<string, unknown>,
  to: Record<string, Value>,
): string {
  let changed = text
  for (const [key, value] of Object.entries(to)) changed = set(changed, [...path, key], value)
  for (const key of Object.keys(from)) {
    if (!(key in to)) changed = remove(changed, [...path, key])
  }
  return changed
}

function insert(
  text: string,
  path: Path,
  value: Value,
  index?: number,
  block?: boolean,
): string {
  const found = locate(read(text), path)
  if (found.missing.length > 0 || !isSeq(found.node)) {
    const node = found.node
    if (found.missing.length === 0 && !(isScalar(node) && node.value === null)) {
      throw new Refused(found.anchored ? ANCHORED : UNSAFE)
    }
    return set(text, path, [value])
  }
  if (found.anchored) throw new Refused(ANCHORED)
  const holder = found.node as unknown as CollectionNode
  const place = Math.min(index ?? holder.items.length, holder.items.length)
  // An empty list is always `[]`, so there is an item to take the style of otherwise.
  const changed =
    block && canUnfold(holder, found.hops)
      ? unfold(text, found.hops, holder, (indent) => listItem(value, indent))
      : add(text, holder, place, null, value)
  return checked(text, changed, (whole) => {
    ;(at(whole, path) as unknown as unknown[]).splice(place, 0, value)
  })
}

function remove(text: string, path: Path): string {
  const found = locate(read(text), path)
  if (found.missing.length > 0 || found.hops.length === 0) return text
  if (found.anchored || holdsAnchor(found.node)) throw new Refused(ANCHORED)
  return checked(text, takeOut(text, found.hops), (whole) => {
    const holder = at(whole, path.slice(0, -1))
    if (Array.isArray(holder)) holder.splice(path.at(-1) as number, 1)
    else delete holder[String(path.at(-1))]
  })
}

function rename(text: string, path: Path, to: string): string {
  const found = locate(read(text), path)
  const last = found.hops.at(-1)
  if (found.missing.length > 0 || !last || !isMap(last.holder)) throw new Refused(UNSAFE)
  const key = (last.holder.items[last.index] as PairLike).key as Scalar & Ranged
  const from = String(key.value)
  if (from === to) return text
  if (found.anchored) throw new Refused(ANCHORED)
  if (indexIn(last.holder, to) >= 0) throw new Refused(`There is already a \`${to}\` here.`)
  const written = inlineScalar(to, Boolean(last.holder.flow), key.type ?? undefined)
  const changed = splice(text, key.range[0], key.range[1], written)
  return checked(text, changed, (whole) => {
    const holder = at(whole, path.slice(0, -1))
    holder[to] = holder[from]
    delete holder[from]
  })
}
