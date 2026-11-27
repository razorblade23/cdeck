import { useComments } from './api'

/**
 * The Comments of a Linked Task's Issue, oldest first, as wrapped raw text, with a button to read
 * them again. They are read when this appears, so render it only where they are to be seen. A
 * failure to read them is shown here and touches nothing else.
 */
export function CommentsSection({ taskId, issueNumber }: { taskId: number; issueNumber: number }) {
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
        <p role="alert" style={{ color: 'crimson', margin: 0, overflowWrap: 'anywhere' }}>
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
            <li key={index} style={{ borderLeft: '3px solid #8884', paddingLeft: '0.5rem' }}>
              <small style={{ display: 'block', opacity: 0.7, overflowWrap: 'anywhere' }}>
                <strong>{comment.author ?? 'Deleted account'}</strong> ·{' '}
                <time dateTime={comment.created_at}>
                  {new Date(comment.created_at).toLocaleString()}
                </time>
              </small>
              <p style={{ margin: 0, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
                {comment.text}
              </p>
            </li>
          ))}
        </ol>
      )}
      {hidden > 0 && (
        <p style={{ margin: 0, fontSize: '0.85rem', opacity: 0.7 }}>
          {hidden} hidden {hidden === 1 ? 'comment' : 'comments'} on GitHub
        </p>
      )}
    </section>
  )
}
