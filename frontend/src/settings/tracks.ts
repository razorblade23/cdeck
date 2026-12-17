/** What a Track is to these helpers: as the server lists them, in the order shown. */
export type TrackItem = { name: string; built_in: boolean; in_order: boolean }

/** The Track's place, as the form's select holds it. */
export const APART = 'apart'
export const FIRST = 'first'
const AFTER = 'after:'

export const MAX_NAME = 24
export const MAX_DESCRIPTION = 300

/** What the name field keeps of what is typed: lowercase, as a Track's name is. */
export const typedName = (typed: string) => typed.toLowerCase().replace(/\s/g, '')

/**
 * The places a Track may take: apart from the size order, or before the first Track in it, or
 * after any of them. `own` is left out, as a Track can't follow itself.
 */
export function placeOptions(tracks: TrackItem[], own?: string) {
  const order = tracks.filter((t) => t.in_order && t.name !== own)
  return [
    { value: APART, label: 'Apart from the size order' },
    ...(order.length > 0 ? [{ value: FIRST, label: `Before ${order[0].name}` }] : []),
    ...order.map((t) => ({ value: AFTER + t.name, label: `After ${t.name}` })),
  ]
}

/** Where a Track stands now, as a place of `placeOptions`. */
export function placeOf(tracks: TrackItem[], name: string): string {
  const order = tracks.filter((t) => t.in_order)
  const at = order.findIndex((t) => t.name === name)
  if (at < 0) return APART
  return at === 0 ? FIRST : AFTER + order[at - 1].name
}

/** The place as the server takes it. */
export function placeBody(place: string): { in_order: boolean; after: string | null } {
  if (place === APART) return { in_order: false, after: null }
  return { in_order: true, after: place.startsWith(AFTER) ? place.slice(AFTER.length) : null }
}

/** What the place means for a Run's moves, under the select. */
export function placeHint(place: string): string {
  return place === APART
    ? 'cdeck asks you at a Gate before a Run moves a Task to or from it.'
    : 'cdeck asks you at a Gate before a Run moves a Task up to it, or up from it.'
}

/** The Tracks a Project picks a Workflow for, after Triage: all but `human`, in the order shown. */
export const pickedTracks = <T extends TrackItem>(tracks: T[]) =>
  tracks.filter((t) => t.name !== 'human')

/** The Tracks shown in the size order, then those apart from it, `human` last. */
export function grouped<T extends TrackItem>(tracks: T[]): { inOrder: T[]; apart: T[] } {
  const apart = tracks.filter((t) => !t.in_order)
  return {
    inOrder: tracks.filter((t) => t.in_order),
    apart: [...apart.filter((t) => t.name !== 'human'), ...apart.filter((t) => t.name === 'human')],
  }
}
