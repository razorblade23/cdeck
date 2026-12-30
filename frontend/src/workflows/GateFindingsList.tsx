import { useId } from 'react'
import { gateFindingsView, MARKS, pressed, type GateFindings, type Marks } from './gateFindings'

/** The open blocking findings at a Gate, each to mark as Wrong or Defer (ADR-0075). */
export function GateFindingsList({
  findings,
  marks,
  onMark,
}: {
  findings: GateFindings
  marks: Marks
  onMark: (marks: Marks) => void
}) {
  const view = gateFindingsView(findings, marks)
  const heading = useId()
  return (
    <section className="run-gate-findings" aria-labelledby={heading}>
      <h3 id={heading}>
        Blocking findings
        {view.items.length > 0 && <small className="muted">{view.items.length} open</small>}
      </h3>
      <p className="muted">{view.hint ?? 'No blocking finding is open.'}</p>
      {view.items.length > 0 && (
        <ul className="run-finding-rows">
          {view.items.map((item) => (
            <li key={item.key}>
              <p className="run-finding-title">
                <span className="muted">#{item.number}</span> {item.title}
              </p>
              <p className="run-finding-facts muted">{item.facts}</p>
              <p className="run-finding-text">{item.problem}</p>
              {item.wrong.map((line) => (
                <p key={line} className="run-finding-text">
                  {line}
                </p>
              ))}
              <div className="run-row" role="group" aria-label={`Finding #${item.number}`}>
                {MARKS.map(({ state, label }) => (
                  <button
                    key={state}
                    type="button"
                    aria-pressed={item.mark === state}
                    onClick={() => onMark(pressed(marks, item.key, state))}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
