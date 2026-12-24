import { useState } from 'react'
import { PullRequestSection } from '../tasks/PullRequestSection'
import { noteByWhom } from '../tasks/timeline'
import { openRun } from '../navigation'
import { useEvidence, useIssueChange, useRunText, type Run } from './api'
import { conflictRows, diffRows, evidenceSections, type EvidenceSection } from './evidence'
import { TEXT_CHANGED_WARNING } from './runSummary'
import { isUnfinished } from './runStates'

/**
 * The evidence of a Run: what cdeck chooses to show for what the Run is. Nothing is read until it
 * is opened, and then only once, so the polls of the Run do not read it again.
 */
export function EvidencePart({ run }: { run: Run }) {
  const [open, setOpen] = useState(false)
  if (evidenceSections(run).length === 0) return null
  return (
    <details
      className="run-evidence"
      open={open}
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary>Evidence</summary>
      {open && <EvidenceBlocks run={run} />}
    </details>
  )
}

/** Every part of a Run's evidence, in order. With none, a line says so. */
export function EvidenceBlocks({ run }: { run: Run }) {
  const sections = evidenceSections(run)
  if (sections.length === 0) return <p className="muted">There is no evidence for this Run.</p>
  return (
    <div className="run-stack">
      {sections.map((section) => (
        <EvidenceBlock key={section.kind} run={run} section={section} />
      ))}
    </div>
  )
}

function EvidenceBlock({ run, section }: { run: Run; section: EvidenceSection }) {
  switch (section.kind) {
    case 'diff':
      return <DiffEvidence runId={run.id} />
    case 'pull-request':
      return (
        <PullRequestSection
          taskId={run.task_id}
          hasBranch
          unfinishedRun={isUnfinished(run.state)}
        />
      )
    case 'issue':
      return <IssueEvidence run={run} />
    case 'summary':
      return (
        <section aria-label="Summary">
          <strong>Latest summary</strong>
          <pre className="run-plain">{section.text}</pre>
        </section>
      )
    case 'plan-limits':
      return (
        <section aria-label="Plan limits">
          {section.lines.map((line) => (
            <p key={line} className="muted">
              {line}
            </p>
          ))}
        </section>
      )
    case 'questions':
      return (
        <section aria-label="Questions">
          <strong>Questions</strong>
          <p className="run-gate-message">{section.text}</p>
        </section>
      )
    case 'delegations':
      return (
        <section aria-label="Delegate list">
          {section.items.map((delegation) => (
            <div key={delegation.heading} className="run-delegation">
              <p>{delegation.heading}</p>
              {delegation.problem && <p role="alert">{delegation.problem}</p>}
              <ol>
                {delegation.items.map((item, index) => (
                  <li key={index}>
                    <strong>{item.title}</strong>
                    {item.body && <pre>{item.body}</pre>}
                  </li>
                ))}
              </ol>
            </div>
          ))}
        </section>
      )
    case 'track-change':
      return (
        <dl aria-label="Track change" className="run-gate-message">
          <dt>Assessment before</dt>
          <dd>{section.view.before}</dd>
          <dt>Assessment after</dt>
          <dd>{section.view.after}</dd>
          <dt>Track</dt>
          <dd>{section.view.change}</dd>
          <dt>Rule that matched</dt>
          <dd>{section.view.rule}</dd>
          <dt>Reason, from the Agent</dt>
          <dd>{section.view.reason}</dd>
          <dt>Workflow that would run</dt>
          <dd>{section.view.workflow}</dd>
        </dl>
      )
    case 'failure':
      return (
        <p className="run-failure" role="note">
          {section.reason}
        </p>
      )
    case 'limits':
      return <p className="muted">Limits: {section.text}</p>
  }
}

function DiffEvidence({ runId }: { runId: number }) {
  const evidence = useEvidence(runId, true)
  if (evidence.isPending) return <p>Reading…</p>
  if (evidence.error) return <p role="alert">{evidence.error.message}</p>
  const rows = diffRows(evidence.data)
  const conflicts = conflictRows(evidence.data)
  return (
    <section aria-label="Changed files">
      {(conflicts.lines.length > 0 || conflicts.unchecked) && (
        <div className="run-stack" aria-label="Conflicts with other Tasks">
          {conflicts.unchecked && <p className="muted">{conflicts.unchecked}</p>}
          {conflicts.lines.length > 0 && (
            <ul className="run-plain">
              {conflicts.lines.map((line) => (
                <li key={line.taskId} className="run-failure">
                  {line.runId !== null ? (
                    <button type="button" onClick={() => openRun(line.runId!)}>
                      {line.text}
                    </button>
                  ) : (
                    line.text
                  )}{' '}
                  in{' '}
                  {line.files.map((file, i) => (
                    <span key={file}>
                      {i > 0 && ', '}
                      <code>{file}</code>
                    </span>
                  ))}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <p>{rows.total}</p>
      <ul className="run-plain">
        {rows.files.map((file) => (
          <li key={file.path}>
            <code>{file.path}</code> <small>{file.text}</small>
          </li>
        ))}
      </ul>
    </section>
  )
}

/** The Task’s text as it reads now, its Notes and Issue Comments too, and a warning if it changed
 * since you approved. */
function IssueEvidence({ run }: { run: Run }) {
  const issue = useRunText(run.id)
  const change = useIssueChange(run.id, true, run.asking?.attempt_id)
  if (issue.isPending) return <p>Reading…</p>
  if (issue.error) return <p role="alert">{issue.error.message}</p>
  const text = issue.data
  return (
    <section aria-label="Task text" className="run-stack">
      {change.data?.changed && (
        <p className="run-warning" role="status">
          {TEXT_CHANGED_WARNING} You can still answer.
        </p>
      )}
      <strong>{text.title}</strong>
      <pre className="run-plain">{text.body || '(no body)'}</pre>
      {text.notes?.map((note, index) => (
        <div key={`note-${index}`}>
          <small className="muted">Note by {noteByWhom(note)}</small>
          <pre className="run-plain">{note.text}</pre>
        </div>
      ))}
      {text.comments?.map((comment, index) => (
        <div key={index}>
          <small className="muted">{comment.author ?? 'unknown'}</small>
          <pre className="run-plain">{comment.text}</pre>
        </div>
      ))}
    </section>
  )
}
