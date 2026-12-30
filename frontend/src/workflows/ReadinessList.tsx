import { lineDocsUrl, readinessView, type Readiness } from './readiness'

/** Why a Run is or isn't ready to merge, on its page and in the Merge dialog. */
export function ReadinessList({
  found,
  withFindings = false,
  merged = false,
}: {
  found: Readiness
  withFindings?: boolean
  merged?: boolean
}) {
  const view = readinessView(found, withFindings, merged)
  return (
    <section className="readiness" aria-label="Ready to merge">
      <p className="readiness-head" data-tone={view.head.tone ?? undefined}>
        {view.head.text}
      </p>
      <ul>
        {view.lines.map((line) => {
          const docs = lineDocsUrl(line)
          return (
            <li key={line}>
              {docs ? (
                <a href={docs} target="_blank" rel="noreferrer">
                  {line}
                </a>
              ) : (
                line
              )}
            </li>
          )
        })}
        {view.named.map((line) => (
          <li key={line} className="muted">
            {line}
          </li>
        ))}
      </ul>
    </section>
  )
}
