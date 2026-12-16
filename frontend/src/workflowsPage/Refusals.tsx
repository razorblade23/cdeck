/** What is shown of a request about a Workflow file that was refused. */
import { ApiError } from '../api/client'
import { ProblemText } from '../workflows/ProblemText'

/** What a save or a new file would widen, to be confirmed. */
export function WideningList({ changes }: { changes: string[] | undefined }) {
  return (
    <ul className="workflow-widening">
      {changes?.map((change, i) => (
        <li key={i}>{change}</li>
      ))}
    </ul>
  )
}

/** Why it was refused, with **Reload** where the file has changed on disk. */
export function FileRefusal({ error, onReload }: { error: Error; onReload: () => void }) {
  return (
    <div className="run-stack" role="alert">
      <span className="workflow-problem">
        <ProblemText message={error.message} />
      </span>
      {error instanceof ApiError && error.reason === 'file_changed' && (
        <div className="run-row">
          <button type="button" onClick={onReload}>
            Reload
          </button>
        </div>
      )}
    </div>
  )
}
