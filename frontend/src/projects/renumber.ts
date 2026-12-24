/** What the Renumber dialog says of the API's preview. */

// Types only, so that node's test runner can load this file.
import type { components } from '../api/schema'

type Preview = components['schemas']['RenumberPreview']
type Range = Pick<Preview, 'task_count' | 'old_first' | 'old_last' | 'new_first' | 'new_last'>

const PLACES: Record<string, string> = {
  title: 'title',
  text: 'text',
  handoff_note: 'Handoff note',
  note: 'Note',
}

const span = (first: number | null, last: number | null) =>
  first === last ? `T-${first}` : `T-${first} to T-${last}`

/** How many Tasks, and their old and new numbers; null without Tasks, as the refusal says so. */
export function rangeSentence(p: Range): string | null {
  if (p.task_count === 0) return null
  if (p.task_count === 1) return `1 Task, now T-${p.old_first}, becomes T-${p.new_first}.`
  return (
    `${p.task_count} Tasks, now from T-${p.old_first} to T-${p.old_last}, ` +
    `become ${span(p.new_first, p.new_last)}.`
  )
}

export function mentionSentence(p: Pick<Preview, 'mention_count' | 'texts'>): string {
  if (p.mention_count === 0) return 'No mentions to rewrite.'
  const mentions = p.mention_count === 1 ? '1 mention' : `${p.mention_count} mentions`
  const texts = p.texts.length === 1 ? '1 text' : `${p.texts.length} texts`
  return `${mentions} in ${texts} ${p.mention_count === 1 ? 'is' : 'are'} rewritten.`
}

/** A line for each text to be rewritten, naming its Task by the number it has now. */
export function textLines(texts: Preview['texts']): { key: string; line: string }[] {
  return texts.map((text, i) => ({
    key: `${text.task_id}-${text.place}-${i}`,
    line:
      `T-${text.task_number}, ${PLACES[text.place] ?? text.place}: ` +
      text.mentions.map((m) => `T-${m.old} → T-${m.new}`).join(', '),
  }))
}

export function doneSentence(p: Pick<Preview, 'task_count' | 'new_first' | 'new_last'>): string {
  if (p.task_count === 1) return `Renumbered: the Task is now T-${p.new_first}.`
  return `Renumbered: the ${p.task_count} Tasks are now ${span(p.new_first, p.new_last)}.`
}
