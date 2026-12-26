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

/** From how many Comments on, only the newest shows until the earlier ones are asked for. */
export const EARLIER_COMMENTS_FROM = 3

/**
 * What of the merged timeline shows: every Note, and of 3 or more Comments only the newest, unless
 * the earlier ones are to show. `earlier` is how many Comments come before the newest when they
 * can be hidden, and 0 when they never are; the order of what shows is kept.
 */
export function visibleTimeline(
  entries: readonly TimelineEntry[],
  showEarlier: boolean,
): { entries: TimelineEntry[]; earlier: number } {
  const comments = entries.filter((entry) => entry.kind === 'comment')
  if (comments.length < EARLIER_COMMENTS_FROM) return { entries: [...entries], earlier: 0 }
  const earlier = comments.length - 1
  if (showEarlier) return { entries: [...entries], earlier }
  const newest = comments[comments.length - 1]
  return {
    entries: entries.filter((entry) => entry.kind === 'note' || entry === newest),
    earlier,
  }
}

/** Who wrote a Note, as it is shown. */
export function noteAuthor(note: Pick<Note, 'author'>): string {
  return note.author === 'agent' ? 'Agent' : note.author === 'cdeck' ? 'cdeck' : 'You'
}

/** Who wrote a Note, in a sentence: "Note by …". Any author but an Agent and cdeck is you. */
export function noteByWhom(note: { author: string }): string {
  return note.author === 'agent' ? 'an Agent' : note.author === 'cdeck' ? 'cdeck' : 'you'
}

/**
 * Whether a Note's form holds something not saved yet: files listed, whatever has become of the
 * Note, or, while it is still `writing`, text that was changed.
 */
export function noteUnsaved({
  text,
  initial,
  writing,
  listed,
}: {
  text: string
  initial: string
  writing: boolean
  listed: boolean
}): boolean {
  return listed || (writing && text.trim() !== initial.trim())
}
