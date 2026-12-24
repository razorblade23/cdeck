import { useState } from 'react'
import type { DifferenceView, ResolutionsView } from './gateSheet'

/** The Conflicts an Agent resolved, each with its files; the differences are folded until opened. */
export function Resolutions({ view }: { view: ResolutionsView }) {
  return (
    <div className="run-resolutions">
      {view.moved && (
        <p className="run-warning" role="status">
          {view.moved}
        </p>
      )}
      {view.resolutions.map((resolution) => (
        <section key={resolution.key} aria-label={`Conflict resolved in ${resolution.heading}`}>
          <dl className="run-conflict-sides" aria-label="Branches">
            {resolution.sides.map((side) => (
              <div key={side.label}>
                <dt>{side.label}</dt>
                <dd>
                  <code>{side.branch}</code>
                  {side.children.length > 0 && (
                    <ul aria-label={`Tasks on ${side.branch}`}>
                      {side.children.map((child) => (
                        <li key={child}>{child}</li>
                      ))}
                    </ul>
                  )}
                </dd>
              </div>
            ))}
          </dl>
          <p className="muted">{resolution.heading}</p>
          {resolution.tested && <p className="run-step-note">{resolution.tested}</p>}
          <ul className="run-resolved-files" aria-label="Files in Conflict">
            {resolution.files.map((file) => (
              <li key={file.path}>
                <code>{file.path}</code>
                <p className="run-gate-message">{file.reason}</p>
                {file.differences.map((difference) => (
                  <Difference key={difference.heading} view={difference} />
                ))}
              </li>
            ))}
          </ul>
          {resolution.otherFiles.length > 0 && (
            <>
              <p className="run-other-files">Other files the Agent changed</p>
              <ul className="run-resolved-files" aria-label="Other files the Agent changed">
                {resolution.otherFiles.map((file) => (
                  <li key={file.path}>
                    <code>{file.path}</code>
                    <Difference view={file.difference} />
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      ))}
    </div>
  )
}

/** One difference. Its lines, which may be many, are drawn only once it is opened. */
function Difference({ view }: { view: DifferenceView }) {
  const [open, setOpen] = useState(false)
  if (view.lines.length === 0) {
    return (
      <p className="muted">
        {view.heading}: {view.note ?? 'it differs.'}
      </p>
    )
  }
  return (
    <details open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>{view.heading}</summary>
      {view.note && <p className="muted">{view.note}</p>}
      {open && (
        <pre className="run-diff" tabIndex={0} aria-label={view.heading}>
          {view.lines.map((line, index) => (
            <span key={index} data-kind={line.kind}>
              {line.text + '\n'}
            </span>
          ))}
        </pre>
      )}
      {view.cut && (
        <p className="run-warning" role="note">
          {view.cut}
        </p>
      )}
    </details>
  )
}
