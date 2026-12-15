import type { Task } from './api'

type Label = Task['labels'][number]

/** Who set a Label and when, for its tooltip. */
export function labelOriginText(label: Pick<Label, 'origin' | 'created_at'>, locale?: string) {
  const who =
    label.origin === 'user'
      ? 'You'
      : label.origin === 'agent'
        ? 'An Agent'
        : 'Copied from its Issue'
  const when = new Date(label.created_at).toLocaleString(locale)
  return label.origin === 'copied' ? `${who}, ${when}` : `${who} set it, ${when}`
}

/** Whether the Task already has a Label of this name, which Labels tell apart without case. */
export function hasLabel(labels: readonly Pick<Label, 'name'>[], name: string) {
  const wanted = name.trim().toLowerCase()
  return labels.some((label) => label.name.toLowerCase() === wanted)
}
