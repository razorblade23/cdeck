import { useId } from 'react'
import { openTaskInCdeck } from '../tasks/taskOpening'
import type { FindingTaskLink } from './findingTask'
import { findingsSection, type FindingRow, type StepFindings } from './findings'

/** The section **Findings** of a Run's page (ADR-0075): nothing for a Run that has none to have. */
export function RunFindings({
  found,
  projectId,
}: {
  found: StepFindings[] | null
  projectId: number
}) {
  const section = findingsSection(found)
  const heading = useId()
  if (section === null) return null
  return (
    <section className="run-findings" aria-labelledby={heading}>
      <h2 id={heading}>
        Findings
        {section.open > 0 && <small className="muted">{section.open} open</small>}
      </h2>
      {section.empty && <p className="muted">{section.empty}</p>}
      {section.steps.map((step) => (
        <div key={step.key} className="run-findings-step">
          <h3>
            {step.key}
            {step.pass && <small className="muted">{step.pass}</small>}
          </h3>
          {step.empty && <p className="muted">{step.empty}</p>}
          <Rows rows={[...step.open, ...step.deferred]} projectId={projectId} />
          {step.settledLabel && (
            <details>
              <summary>{step.settledLabel}</summary>
              <Rows rows={step.settled} projectId={projectId} />
            </details>
          )}
        </div>
      ))}
    </section>
  )
}

function Rows({ rows, projectId }: { rows: FindingRow[]; projectId: number }) {
  if (rows.length === 0) return null
  return (
    <ul className="run-finding-rows">
      {rows.map((row) => (
        <li key={row.number}>
          <p className="run-finding-title">
            <span className="muted">#{row.number}</span> {row.title}
          </p>
          <p className="run-finding-facts muted">{row.facts.join(' · ')}</p>
          {row.problem && <p className="run-finding-text">{row.problem}</p>}
          {row.reason && <p className="run-finding-text">Reason: {row.reason}</p>}
          {row.task && <TaskOfFinding task={row.task} projectId={projectId} />}
        </li>
      ))}
    </ul>
  )
}

function TaskOfFinding({ task, projectId }: { task: FindingTaskLink; projectId: number }) {
  return (
    <p className="run-finding-text">
      {task.words}{' '}
      <button
        type="button"
        className="task-reference"
        onClick={() => openTaskInCdeck({ projectId, taskId: task.taskId })}
      >
        {task.name}
      </button>
    </p>
  )
}
