import type { Comments, Note } from './api'

type GitHubComment = Comments['comments'][number]

/** One line of a Task's timeline: a Note, which is only in cdeck, or a Comment from GitHub. */
export type TimelineEntry =
  | { kind: 'note'; at: string; note: Note }
  | { kind: 'comment'; at: string; comment: GitHubComment }

/**
 * The Notes and the Comments in one list, oldest first. Where two share a time, the Comment goes
 * first, then the Notes in the order they were given.
 */
export function mergeTimeline(
  notes: readonly Note[],
  comments: readonly GitHubComment[],
): TimelineEntry[] {
  const entries: TimelineEntry[] = [
    ...comments.map((comment): TimelineEntry => ({
      kind: 'comment',
      at: comment.created_at,
      comment,
    })),
    ...notes.map((note): TimelineEntry => ({
      kind: 'note',
      at: note.created_at,
      note,
    })),
  ]
  // `Array.sort` is stable, so equal times keep the Comments-then-Notes order above.
  return entries.sort((a, b) => Date.parse(a.at) - Date.parse(b.at))
}

/** Who wrote a Note, as it is shown. */
export function noteAuthor(note: Pick<Note, 'author'>): string {
  return note.author === 'agent' ? 'Agent' : note.author === 'cdeck' ? 'cdeck' : 'You'
}

/** Who wrote a Note, in a sentence: "Note by …". Any author but an Agent and cdeck is you. */
export function noteByWhom(note: { author: string }): string {
  return note.author === 'agent' ? 'an Agent' : note.author === 'cdeck' ? 'cdeck' : 'you'
}
