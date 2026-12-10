import { type ReactNode, useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { type MermaidApi, mermaidConfig, mermaidRenderId, renderDiagram } from './mermaid'

let loading: Promise<MermaidApi> | undefined

/**
 * Mermaid, loaded on first use from its own chunk and initialized once. A failed load is not kept,
 * so that a later diagram tries again.
 */
function loadMermaid(): Promise<MermaidApi> {
  loading ??= import('mermaid').then(
    ({ default: mermaid }) => {
      mermaid.initialize(mermaidConfig)
      return mermaid
    },
    (error: unknown) => {
      loading = undefined
      throw error
    },
  )
  return loading
}

/** Removes the element Mermaid renders a diagram in (`d<id>`) if it is left in the page. */
function removeLeftovers(id: string) {
  document.getElementById(`d${id}`)?.remove()
  document.getElementById(`i${id}`)?.remove()
}

/**
 * A fenced `mermaid` block as a diagram. `children`, the block as code, shows while Mermaid loads
 * and stays if the diagram does not render. The SVG is Mermaid's own, made under `strict`; it does
 * not pass through the markdown sanitizer (ADR-0025).
 */
export function MermaidDiagram({ source, children }: { source: string; children: ReactNode }) {
  const id = mermaidRenderId(useId())
  const [rendered, setRendered] = useState<{ source: string; svg: string } | null>(null)
  const box = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let current = true
    void renderDiagram(loadMermaid, id, source, removeLeftovers).then((svg) => {
      if (current) setRendered(svg === null ? null : { source, svg })
    })
    return () => {
      current = false
    }
  }, [id, source])

  // Mermaid fits most diagrams to the column (width 100%, max-width their own). Keep each at its
  // own width instead, so that a wide one scrolls within its box, as a wide code block does.
  useLayoutEffect(() => {
    const svg = box.current?.querySelector('svg')
    if (svg?.style.maxWidth) svg.style.width = svg.style.maxWidth
  }, [rendered])

  if (rendered === null || rendered.source !== source) return children
  return (
    <div ref={box} className="mermaid-diagram" dangerouslySetInnerHTML={{ __html: rendered.svg }} />
  )
}
