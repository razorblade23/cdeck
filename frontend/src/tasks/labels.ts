import type { Task } from './api'

type Label = Task['labels'][number]

/** Who set a Label and when, for its tooltip. */
export function labelOriginText(label: Pick<Label, 'origin' | 'created_at'>, locale?: string) {
  const who =
    label.origin === 'user'
      ? 'You'
      : label.origin === 'agent'
        ? 'An Agent'
        : label.origin === 'cdeck'
          ? 'cdeck'
          : 'Copied from its Issue'
  const when = new Date(label.created_at).toLocaleString(locale)
  return label.origin === 'copied' ? `${who}, ${when}` : `${who} set it, ${when}`
}

/** Whether the Task already has a Label of this name, which Labels tell apart without case. */
export function hasLabel(labels: readonly Pick<Label, 'name'>[], name: string) {
  const wanted = name.trim().toLowerCase()
  return labels.some((label) => label.name.toLowerCase() === wanted)
}

/** The Workflow that adding this Label begins, if a live Trigger names it (not told by case). */
export function beginsWorkflow(
  triggers: readonly { label: string; workflow_name: string }[],
  name: string,
): string | undefined {
  const wanted = name.trim().toLowerCase()
  return triggers.find((trigger) => trigger.label.toLowerCase() === wanted)?.workflow_name
}

/** Whether your adding the Label would still change it: one you set already, it would not. */
export function canMakeYours(label: Pick<Label, 'origin'>) {
  return label.origin !== 'user'
}

/**
 * Who set a Label, as short as it can be said beside it: `You, Dec 15`, or `Agent, Dec 15`, and
 * `From Issue` for a copied one. The year is added for another year than this one.
 */
export function labelOriginShort(
  label: Pick<Label, 'origin' | 'created_at'>,
  locale?: string,
  now: Date = new Date(),
) {
  if (label.origin === 'copied') return 'From Issue'
  const at = new Date(label.created_at)
  const date = at.toLocaleDateString(locale, {
    month: 'short',
    day: 'numeric',
    ...(at.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' }),
  })
  const who = label.origin === 'user' ? 'You' : label.origin === 'cdeck' ? 'cdeck' : 'Agent'
  return `${who}, ${date}`
}
