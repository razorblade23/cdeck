/**
 * The DOM-free part of Mermaid diagrams in rendered markdown: the config, the render id and the
 * decision to fall back to the code block. Mermaid itself is loaded and called by Mermaid.tsx.
 * See docs/markdown.md and ADR-0025.
 */
import type { Element } from 'hast'

/**
 * Given once to `mermaid.initialize`. `strict` sanitizes labels and turns `click` directives off;
 * a diagram's `%%{init}%%` cannot change it, nor `suppressErrorRendering`, which keeps Mermaid from
 * drawing its error diagram and makes it remove its temporary element when a render fails.
 * `sandbox` is not used: it renders into an iframe, and cdeck removes every iframe.
 */
export const mermaidConfig = {
  startOnLoad: false,
  securityLevel: 'strict',
  theme: 'dark',
  suppressErrorRendering: true,
  logLevel: 'fatal',
} as const

/**
 * The id Mermaid renders a diagram under, from the diagram's React `useId`: unique on the page, and
 * a valid CSS id, since Mermaid scopes the diagram's styles with it.
 */
export function mermaidRenderId(reactId: string): string {
  return `mermaid-${reactId.replace(/[^\w-]/g, '')}`
}

/**
 * The ids of the elements Mermaid adds to the page while it renders diagram `id`: the box it draws
 * in (`d<id>`), or the iframe it would use in `sandbox` mode (`i<id>`). A failed render may leave one.
 */
export function mermaidScratchIds(id: string): string[] {
  return [`d${id}`, `i${id}`]
}

/**
 * The source of a `<pre>` that is a fenced `mermaid` block, or null if it is any other code block.
 * A `<code>` holding markup, as raw HTML may, is not a diagram: its text is not what was written.
 */
export function mermaidSource(pre: Element): string | null {
  const [code, ...rest] = pre.children
  if (rest.length > 0 || code?.type !== 'element' || code.tagName !== 'code') return null
  const classes = code.properties.className
  if (!Array.isArray(classes) || !classes.includes('language-mermaid')) return null
  let source = ''
  for (const child of code.children) {
    if (child.type !== 'text') return null
    source += child.value
  }
  return source
}

/** The part of the Mermaid API cdeck calls. */
export interface MermaidApi {
  parse(text: string, options: { suppressErrors: true }): Promise<unknown>
  render(id: string, text: string): Promise<{ svg: string }>
}

/**
 * The SVG of diagram `text`, rendered under `id`, or null when the code block should stay: Mermaid
 * did not load, the text does not parse, or rendering failed. Nothing is logged. After a failed
 * render, `removeLeftovers` takes away whatever Mermaid left in the page under `id`.
 */
export async function renderDiagram(
  load: () => Promise<MermaidApi>,
  id: string,
  text: string,
  removeLeftovers: (id: string) => void,
): Promise<string | null> {
  let mermaid: MermaidApi
  try {
    mermaid = await load()
    if ((await mermaid.parse(text, { suppressErrors: true })) === false) return null
  } catch {
    return null
  }
  try {
    return (await mermaid.render(id, text)).svg
  } catch {
    removeLeftovers(id)
    return null
  }
}
