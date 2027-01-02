import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { contrast } from './projects/colour.ts'

// The focus ring of a dimmed button as index.css draws it. An element's opacity dims its outline
// too, so what is measured is the ring's colour after that. Only what index.css says of the button
// by itself counts: rules for a button inside something else, and those in an @media, are left out.

const css = readFileSync(new URL('./index.css', import.meta.url), 'utf8').replace(
  /\/\*[\s\S]*?\*\//g,
  '',
)

type Rule = { selector: string; declarations: Map<string, string> }
type Button = { classes: string[]; attributes: Record<string, string>; states: string[] }

/** The rules outside any at-rule, in order. */
function topLevelRules(): Rule[] {
  const rules: Rule[] = []
  for (let at = 0; ; ) {
    const open = css.indexOf('{', at)
    if (open < 0) return rules
    let end = open + 1
    for (let depth = 1; depth > 0; end++) {
      if (css[end] === '{') depth++
      if (css[end] === '}') depth--
    }
    const selector = css.slice(at, open).trim()
    if (!selector.startsWith('@')) {
      const declarations = new Map<string, string>()
      for (const line of css.slice(open + 1, end - 1).split(';')) {
        const colon = line.indexOf(':')
        if (colon > 0) declarations.set(line.slice(0, colon).trim(), line.slice(colon + 1).trim())
      }
      rules.push({ selector, declarations })
    }
    at = end
  }
}

/** The selectors of a list, split at the commas outside brackets. */
function alternatives(list: string): string[] {
  const found = ['']
  let depth = 0
  for (const c of list) {
    if (c === '(' || c === '[') depth++
    if (c === ')' || c === ']') depth--
    if (c === ',' && depth === 0) found.push('')
    else found[found.length - 1] += c
  }
  return found.map((s) => s.trim())
}

const SIMPLE =
  /^(?:(\*|[a-z][\w-]*)|\.([\w-]+)|\[([\w-]+)(?:=['"]?([^'"\]]*)['"]?)?\]|:([\w-]+)(\()?)/

/** How specific the selector is for the button: classes × 1000 + tags, or null if it isn't for it. */
function specificity(selector: string, button: Button): number | null {
  let total = 0
  for (let rest = selector; rest; ) {
    const part = SIMPLE.exec(rest)
    // A combinator, a pseudo-element or an id: not the button by itself.
    if (!part) return null
    const [text, tag, className, attribute, value, pseudo, opens] = part
    rest = rest.slice(text.length)
    if (tag) {
      if (tag !== '*' && tag !== 'button') return null
      if (tag !== '*') total += 1
    } else if (className) {
      if (!button.classes.includes(className)) return null
      total += 1000
    } else if (attribute) {
      const has = button.attributes[attribute]
      if (has === undefined || (value !== undefined && has !== value)) return null
      total += 1000
    } else if (opens) {
      let end = 0
      for (let depth = 1; depth > 0; end++) {
        if (rest[end] === '(') depth++
        if (rest[end] === ')') depth--
      }
      const inner = rest.slice(0, end - 1)
      rest = rest.slice(end)
      if (!['where', 'is', 'not'].includes(pseudo)) return null
      const matched = alternatives(inner)
        .map((s) => specificity(s, button))
        .filter((s) => s !== null)
      if ((pseudo === 'not') === matched.length > 0) return null
      if (pseudo === 'is') total += Math.max(...matched)
      if (pseudo === 'not') total += 1000
    } else {
      if (!button.states.includes(pseudo)) return null
      total += 1000
    }
  }
  return total
}

const rules = topLevelRules()

/** The value that wins for the button among the properties named, which set the same thing. */
function winning(button: Button, ...properties: string[]): string | undefined {
  let best = -1
  let value: string | undefined
  for (const { selector, declarations } of rules) {
    const property = properties.find((p) => declarations.has(p))
    if (!property) continue
    for (const one of alternatives(selector)) {
      const s = specificity(one, button)
      if (s === null || s < best) continue
      best = s
      value = declarations.get(property)
    }
  }
  return value
}

/** The first colour in a value: a hex one, or a variable of :root that is one. */
function hex(value: string | undefined): string {
  const name = value && /var\((--[\w-]+)/.exec(value)?.[1]
  const source = name ? new RegExp(`${name}:\\s*(#[0-9a-f]{6});`).exec(css)?.[1] : value
  const colour = source && /#[0-9a-f]{6}/i.exec(source)?.[0]
  assert.ok(colour, `no colour to read in ${value}`)
  return colour
}

/** `colour` at `opacity` over `ground`. */
function over(colour: string, ground: string, opacity: number): string {
  const channel = (c: string, at: number) => parseInt(c.slice(at, at + 2), 16)
  const mixed = [1, 3, 5].map((at) =>
    Math.round(channel(colour, at) * opacity + channel(ground, at) * (1 - opacity)),
  )
  return `#${mixed.map((c) => c.toString(16).padStart(2, '0')).join('')}`
}

/** The contrast of the focused button's ring against the panel it lies on. */
function ringContrast(classes: string[], attributes: Record<string, string>): number {
  const button = { classes, attributes, states: ['focus-visible', 'focus'] }
  const ground = hex('var(--panel-bg)')
  const ring = hex(winning(button, 'outline-color', 'outline'))
  const filtered = /opacity\(([\d.]+)\)/.exec(winning(button, 'filter') ?? '')?.[1]
  const opacity = Number(winning(button, 'opacity') ?? 1) * Number(filtered ?? 1)
  return contrast(over(ring, ground, opacity), ground)
}

for (const [name, classes] of [
  ['a button', []],
  ['Continue fresh', ['quiet-button']],
  ['an icon button', ['icon-button']],
] as [string, string[]][]) {
  test(`the focus ring of ${name} is 3:1 or more against the panel`, () => {
    const ratio = ringContrast(classes, {})
    assert.ok(ratio >= 3, `the ring is ${ratio.toFixed(2)}:1`)
  })

  test(`the focus ring of ${name} that is aria-disabled is 3:1 or more against the panel`, () => {
    const ratio = ringContrast(classes, { 'aria-disabled': 'true' })
    assert.ok(ratio >= 3, `the ring is ${ratio.toFixed(2)}:1`)
  })
}

// With the ring at full strength, what is in the button has to say that it can't be used.

const half = (colour: string, share = 50) => `color-mix(in srgb, ${colour} ${share}%, transparent)`

/** A button that shows the focus ring. */
function focused(
  classes: string[],
  attributes: Record<string, string> = { 'aria-disabled': 'true' },
): Button {
  return { classes, attributes, states: ['focus-visible', 'focus'] }
}

const ground = (button: Button) => winning(button, 'background-color', 'background')
const edge = (button: Button) => winning(button, 'border-color', 'border')
const words = (button: Button) => winning(button, '-webkit-text-fill-color')

test('the words and icon of a focused aria-disabled button are dimmed', () => {
  for (const classes of [[], ['quiet-button'], ['icon-button'], ['icon-button', 'chip-button']]) {
    assert.equal(words(focused(classes)), half('currentcolor'))
  }
  // A child is no button by itself, so its rule is looked for as it is written.
  const icon = rules.find((r) => r.selector.endsWith(':focus-visible > svg'))
  assert.equal(icon?.selector, "button[aria-disabled='true']:not([data-busy]):focus-visible > svg")
  assert.equal(icon.declarations.get('opacity'), '0.5')
})

test('the ground and edge of a focused aria-disabled button are dimmed, those it has', () => {
  assert.equal(ground(focused([])), half('var(--button-bg)'))
  assert.equal(edge(focused([])), half('var(--button-border)'))
  for (const classes of [['quiet-button'], ['icon-button']]) {
    assert.equal(ground(focused(classes)), 'transparent')
    assert.match(edge(focused(classes)) ?? '', /transparent$/)
    assert.doesNotMatch(edge(focused(classes)) ?? '', /color-mix/)
  }
  for (const classes of [[], ['icon-button']]) {
    const primary = focused(classes, { 'aria-disabled': 'true', 'data-variant': 'primary' })
    assert.equal(ground(primary), 'var(--primary-bg-dimmed) border-box')
  }
  const danger = { 'aria-disabled': 'true', 'data-variant': 'danger' }
  assert.equal(edge(focused([], danger)), half('var(--danger)', 30))
  assert.doesNotMatch(edge(focused(['icon-button'], danger)) ?? '', /--danger/)
  const chip = ['icon-button', 'chip-button']
  assert.equal(edge(focused(chip)), half('var(--raised-border)'))
  const outline = { 'aria-disabled': 'true', 'data-variant': 'outline' }
  assert.equal(ground(focused(['icon-button'], outline)), half('var(--button-bg)'))
  assert.equal(edge(focused(['icon-button'], outline)), half('var(--button-border)'))
})

test('the chip of a Track, which shows a state, is dimmed neither at rest nor focused', () => {
  const chip = ['icon-button', 'chip-button']
  const attributes = { 'aria-disabled': 'true', 'data-tone': 'running' }
  assert.equal(winning({ classes: chip, attributes, states: [] }, 'opacity'), '1')
  assert.equal(words(focused(chip, attributes)), 'currentcolor')
  assert.equal(edge(focused(chip, attributes)), 'var(--chip-edge)')
  assert.ok(ringContrast(chip, attributes) >= 3)
})

test('the ground and edge of a focused aria-disabled pressed toggle are dimmed', () => {
  const pressed = { 'aria-disabled': 'true', 'aria-pressed': 'true' }
  const tint = 'color-mix(in srgb, var(--accent) 35%, var(--button-bg))'
  assert.equal(ground(focused([], { 'aria-pressed': 'true' })), tint)
  assert.equal(ground(focused([], pressed)), half(tint))
  assert.equal(edge(focused([], pressed)), half('var(--accent)'))
  assert.equal(ground(focused(['icon-button'], pressed)), 'transparent')
})

// Rules for a button inside something else are looked for as they are written. The dimmed form is
// the same selector and more, so it wins.
for (const [name, selector, colours, dimmed] of [
  [
    'the pressed Read-only switch',
    ":is(.view-bar, .task-title-row) .icon-button[aria-pressed='true']",
    ['var(--warning)', 'var(--warning)'],
    // Its ground shows through its edge, which is the same colour.
    [half('var(--warning)'), 'transparent'],
  ],
  [
    'Take on while the text is edited',
    '.task-panel-head:has(> .task-text-form) ~ .task-panel-actions .panel-primary',
    ['var(--button-bg)', 'var(--button-border)'],
    [half('var(--button-bg)'), half('var(--button-border)')],
  ],
] as [string, string, string[], string[]][]) {
  test(`the ground and edge of ${name} are dimmed while it is aria-disabled and focused`, () => {
    const looks = (written: string) => {
      const found = rules.filter((r) => r.selector === written)
      assert.equal(found.length, 1, `one rule for ${written}`)
      return ['background', 'border-color'].map((p) => found[0].declarations.get(p))
    }
    assert.deepEqual(looks(selector), colours)
    assert.deepEqual(looks(`${selector}[aria-disabled='true']:focus-visible`), dimmed)
  })
}

test('the dimmed ground of a primary button is its own at half strength', () => {
  const gradient = (name: string) => new RegExp(`${name}: ([^;]+);`).exec(css)?.[1]
  const full = gradient('--primary-bg')
  assert.match(full ?? '', /#[0-9a-f]{6}\b/)
  assert.equal(gradient('--primary-bg-dimmed'), full?.replace(/#[0-9a-f]{6}\b/g, '$&80'))
})

test('in forced colours, a focused aria-disabled button is in the colour for what is off', () => {
  const block = /@media \(forced-colors: active\) \{\s*button\[aria-disabled='true'\][^{]*\{([^}]*)\}/
  assert.match(block.exec(css)?.[1] ?? '', /-webkit-text-fill-color: GrayText;/)
  // The icon too, whatever colour a more specific rule gives the button.
  assert.match(css, /:focus-visible > svg \{\s*color: GrayText;\s*opacity: 1;/)
})

test('a busy button, and one that can be used, are not dimmed as they take the focus', () => {
  for (const attributes of [{ 'aria-disabled': 'true', 'data-busy': 'true' }, {}] as Record<string, string>[]) {
    const button = focused([], attributes)
    assert.equal(words(button), undefined)
    assert.equal(ground(button), 'var(--button-bg)')
  }
})
