/** A field for one number that is saved as you leave it or press Enter. */

/** The number typed. Nothing typed is no number, rather than 0. */
export const typedNumber = (typed: string): number => (typed.trim() === '' ? NaN : Number(typed))

/** Whether what is typed (null: nothing since the last save) is another number than the saved. */
export const isTypedUnsaved = (typed: string | null, saved: number): boolean =>
  typed !== null && typedNumber(typed) !== saved

/**
 * What to do with the field as you leave it or press Enter. A number already on its way isn't sent
 * again, as when you press Enter and then leave.
 */
export function onLeave(
  typed: string | null,
  saved: number,
  sending: number | null,
): 'nothing' | 'forget' | 'send' {
  if (typed === null) return 'nothing'
  if (Object.is(typedNumber(typed), sending)) return 'nothing'
  // Back at the saved number, unless another is on its way, which this must then replace.
  if (!isTypedUnsaved(typed, saved) && sending === null) return 'forget'
  return 'send'
}

/** Why a number can't be the cap on local Attempts, or null. */
export const localCapRefusal = (cap: number): string | null =>
  Number.isInteger(cap) && cap >= 1 ? null : 'It must be a whole number, 1 or more.'
