import type { MovePosition } from './stepMove.ts'

/** Where a place for a moved Step is, in words: the list, and the Steps either side. */
export function placeLabel(place: Pick<MovePosition, 'within' | 'after' | 'before'>): string {
  const list = place.within
    ? place.within.repeat
      ? `In ${place.within.condition}, each Pass`
      : `In ${place.within.condition}, ${place.within.otherwise ? 'otherwise' : `case ${place.within.branch}`}`
    : 'Top level'
  if (place.after && place.before) return `${list}, between ${place.after} and ${place.before}`
  if (place.after) return `${list}, after ${place.after}`
  if (place.before) return `${list}, before ${place.before}`
  return `${list}: the only place`
}
