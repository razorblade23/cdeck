import { Markdown } from '../markdown/Markdown'
import { useComments } from './api'

/**
 * The Comments of a Linked Task's Issue, oldest first, rendered as markdown, with a button to read
 * them again. They are read when this appears, so render it only where they are to be seen. A
 * failure to read them is shown here and touches nothing else.
 */
export function CommentsSection({
  taskId,
  issueNumber,
  issueUrl,
  repo,
}: {
  taskId: number
  issueNumber: number
  /** The Issue's GitHub URL: relative links in the Comments resolve against it. */
  issueUrl: string | null
  /** The Project's GitHub repo, which `#123` in the Comments refers to. */
  repo?: string
}) {
  const { data, error, isFetching, refetch } = useComments(taskId, issueNumber)
  const hidden = data?.hidden_count ?? 0

  return (
    <section aria-label="Comments" style={{ display: 'grid', gap: '0.5rem' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
        <h3 style={{ fontSize: '0.85rem', margin: 0 }}>Comments</h3>
        <button type="button" onClick={() => void refetch()} disabled={isFetching}>
          Refresh comments
        </button>
      </div>
      {isFetching && (
        <p role="status" style={{ margin: 0 }}>
          Loading comments…
        </p>
      )}
      {error && !isFetching && (
        <p role="alert" style={{ margin: 0, overflowWrap: 'anywhere' }}>
          Could not read the comments: {error.message}
        </p>
      )}
      {data && data.comments.length === 0 && hidden === 0 && (
        <p style={{ margin: 0 }}>
          <em>This Issue has no comments.</em>
        </p>
      )}
      {data && data.comments.length > 0 && (
        <ol style={{ display: 'grid', gap: '0.75rem', listStyle: 'none', margin: 0, padding: 0 }}>
          {data.comments.map((comment, index) => (
            // The list is only ever replaced as a whole, and its items hold no state.
            <li key={index} className="comment" style={{ paddingLeft: '0.5rem' }}>
              <small className="muted" style={{ display: 'block', overflowWrap: 'anywhere' }}>
                <strong>{comment.author ?? 'Deleted account'}</strong> ·{' '}
                <time dateTime={comment.created_at}>
                  {new Date(comment.created_at).toLocaleString()}
                </time>
              </small>
              <Markdown
                text={comment.text}
                baseUrl={issueUrl ?? undefined}
                repo={repo}
              />
            </li>
          ))}
        </ol>
      )}
      {hidden > 0 && (
        <p className="muted" style={{ margin: 0, fontSize: '0.85rem' }}>
          {hidden} hidden {hidden === 1 ? 'comment' : 'comments'} on GitHub
        </p>
      )}
    </section>
  )
}
