/** How a Note of the text you approve is headed (ADR-0084). */
import { categoryName, type CategoryOrPlain } from '../tasks/noteCategory.ts'
import { noteByWhom } from '../tasks/timeline.ts'

type Noted = {
  author: string
  id?: number | null
  category?: string | null
  superseded_by?: string | null
}

/** `Note 241 · Spec`. A plain Note shows no Category. */
function noteName({ id, category }: Noted): string {
  const name = id == null ? 'Note' : `Note ${id}`
  return category ? `${name} · ${categoryName(category as CategoryOrPlain)}` : name
}

export const noteHeading = (note: Noted) => `${noteName(note)} by ${noteByWhom(note)}`

/** The one line a Superseded Note is shown as: no Step of the Run is given it. */
export const leftOutNoteLine = (note: Noted) =>
  `${noteName(note)} · superseded by ${note.superseded_by} · left out`
