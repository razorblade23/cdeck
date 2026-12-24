import { taskNumber } from '../tasks/taskNumber'
import { useWorkflowDraftSummary, type WorkflowDraft } from '../workflows/api'
import { draftSummary, takenNameNote } from '../workflows/draftSummary'

/**
 * What an opened Draft changes against its file, above the tree: the Steps added, removed and
 * changed, the change in Projects, and what it widens, set apart as a warning. It is of the Draft
 * as it was submitted, not of the text as you go on editing it.
 */
export function DraftSummary({ draft }: { draft: WorkflowDraft }) {
  const read = useWorkflowDraftSummary(draft.file_id)
  const summary = read.data ? draftSummary(read.data) : null
  return (
    <section className="workflow-draft-summary" aria-label="Draft summary">
      <p className="workflow-draft-summary-head">
        <span className="workflow-draft-mark">Draft</span>{' '}
        {draft.task_number != null && `${taskNumber(draft.task_number)} · `}
        {draft.reason}
      </p>
      {summary?.stale && (
        <p className="warning" role="status">
          {draft.is_new
            ? takenNameNote(draft.file_id)
            : 'The file has changed since this Draft was written. The summary compares it with the file as it is now.'}
        </p>
      )}
      {read.error && (
        <p className="warning" role="alert">
          Couldn't summarise the Draft: {read.error.message}
        </p>
      )}
      {read.isPending && <p className="muted">Reading…</p>}
      {summary?.empty && <p className="muted">It changes nothing in the file.</p>}
      {summary && summary.lines.length > 0 && (
        <dl className="workflow-draft-lines">
          {summary.lines.map((line) => (
            <div key={line.label}>
              <dt>{line.label}</dt>
              <dd>{line.items.join(', ')}</dd>
            </div>
          ))}
        </dl>
      )}
      {summary && summary.widens.length > 0 && (
        <div className="workflow-draft-widens">
          <strong>Widens</strong>
          <ul className="workflow-widening">
            {summary.widens.map((w, i) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}
