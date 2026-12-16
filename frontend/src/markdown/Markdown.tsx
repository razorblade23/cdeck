import { useId, type MouseEvent } from 'react'
import ReactMarkdown, { defaultUrlTransform, type Components } from 'react-markdown'
import { rehypePlugins, remarkPlugins, remarkRehypeOptions, taskNumberOfHref } from './markdown'
import { mermaidSource } from './mermaid'
import { MermaidDiagram } from './Mermaid'
import { TaskReference } from './TaskReference'

/**
 * An in-page link scrolls to its target without navigating: a fragment navigation would push
 * history and fire popstate, which closes the Task panel on the phone layout. The target is looked
 * up by id, then by name, in the clicked block only.
 */
function scrollToFragment(event: MouseEvent<HTMLDivElement>) {
  if (!(event.target instanceof Element)) return
  const link = event.target.closest('a[href^="#"]')
  if (!link) return
  event.preventDefault()
  const written = link.getAttribute('href')!.slice(1)
  let decoded = written
  try {
    decoded = decodeURIComponent(written)
  } catch {
    // Not valid encoding: use it as written.
  }
  const find = (attribute: 'id' | 'name', value: string) =>
    event.currentTarget.querySelector(`[${attribute}="${CSS.escape(value)}"]`)
  // A footnote labelled with non-ASCII text has a percent-encoded id: try the href as written too.
  const target =
    find('id', decoded) ?? find('name', decoded) ?? find('id', written) ?? find('name', written)
  target?.scrollIntoView()
}

/** A fenced `mermaid` block is a diagram; every other block renders as react-markdown would. */
const components: Components = {
  a({ node, href, children, ...props }) {
    void node
    const number = href ? taskNumberOfHref(href) : null
    if (number !== null) return <TaskReference number={number} />
    return (
      <a href={href} {...props}>
        {children}
      </a>
    )
  },
  pre({ node, ...props }) {
    const block = <pre {...props} />
    const source = node ? mermaidSource(node) : null
    return source === null ? block : <MermaidDiagram source={source}>{block}</MermaidDiagram>
  },
}

/**
 * GitHub-flavoured markdown, rendered in the browser and sanitized. The one component for every
 * surface that renders markdown; see docs/markdown.md. Images are never loaded: each is a link.
 * Relative links resolve against `baseUrl`, a Linked Task's Issue URL; without one they are text.
 * `#123`, `owner/repo#123` and `@user` link to GitHub when `repo` (the Project's) is given.
 * `T-42` opens that Task in cdeck, or stays text when there is none.
 * A `mermaid` block is drawn as a diagram, with Mermaid loaded on first use.
 */
export function Markdown({ text, baseUrl, repo }: { text: string; baseUrl?: string; repo?: string }) {
  const idPrefix = useId()
  return (
    <div className="markdown" onClick={scrollToFragment}>
      <ReactMarkdown
        remarkPlugins={remarkPlugins}
        rehypePlugins={rehypePlugins(idPrefix, baseUrl, repo)}
        remarkRehypeOptions={remarkRehypeOptions}
        components={components}
        // Keeps the link a `T-42` was made into, which the default drops as of no known scheme.
        urlTransform={(url) => (taskNumberOfHref(url) !== null ? url : defaultUrlTransform(url))}
      >
        {text}
      </ReactMarkdown>
    </div>
  )
}
