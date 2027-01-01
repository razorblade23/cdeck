import type { components } from '../api/schema'
import { taskNumber } from './taskNumber.ts'

type NoteRef = components['schemas']['NoteRef']

/**
 * What a question about a deletion adds, naming the Superseded Notes that would be current again;
 * empty where none would. A Note of another Task than `here` is named with its Task.
 */
export function comingBackSentence(notes: NoteRef[], here?: number): string {
  if (notes.length === 0) return ''
  const names = notes.map(
    (note) =>
      `Note ${note.note_id}` + (note.task_id === here ? '' : ` of ${taskNumber(note.task_number)}`),
  )
  const last = names.pop()
  const listed = names.length > 0 ? `${names.join(', ')} and ${last}` : last
  return ` This makes ${listed} current again.`
}
