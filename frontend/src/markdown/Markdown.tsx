import { useId, type MouseEvent } from 'react'
import ReactMarkdown from 'react-markdown'
import { rehypePlugins, remarkPlugins, remarkRehypeOptions } from './markdown'

/**
 * An in-page link scrolls to its target without navigating: a fragment navigation would push
 * history and fire popstate, which closes the Task panel on the phone layout.
 */
function scrollToFragment(event: MouseEvent<HTMLDivElement>) {
  if (!(event.target instanceof Element)) return
  const link = event.target.closest('a[href^="#"]')
  if (!link) return
  event.preventDefault()
  let id = link.getAttribute('href')!.slice(1)
  try {
    id = decodeURIComponent(id)
  } catch {
    // Not valid encoding: use it as written.
  }
  document.getElementById(id)?.scrollIntoView()
}

/**
 * GitHub-flavoured markdown, rendered in the browser and sanitized. The one component for every
 * surface that renders markdown; see docs/markdown.md. Images are never loaded: each is a link.
 * Relative links resolve against `baseUrl`, a Linked Task's Issue URL; without one they are text.
 */
export function Markdown({ text, baseUrl }: { text: string; baseUrl?: string }) {
  const idPrefix = useId()
  return (
    <div className="markdown" onClick={scrollToFragment}>
      <ReactMarkdown
        remarkPlugins={remarkPlugins}
        rehypePlugins={rehypePlugins(idPrefix, baseUrl)}
        remarkRehypeOptions={remarkRehypeOptions(idPrefix)}
      >
        {text}
      </ReactMarkdown>
    </div>
  )
}
