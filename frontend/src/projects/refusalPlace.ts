/** The lists of Edit project that a refusal can be about one item of. */
export type RefusalField = "tracks" | "kinds" | "areas";

/** Which item of which list a refusal is about: the index in the list as it was sent. */
export type RefusalPlace = { field: RefusalField; place: number };

/**
 * The place a Project API refusal names in its body (`field` and `place`, beside `reason` and
 * `message`), or null for a refusal about the whole list or about anything else.
 */
export function refusalPlace(
  data: Record<string, unknown> | undefined,
): RefusalPlace | null {
  if (!data) return null;
  const { field, place } = data;
  if (field !== "tracks" && field !== "kinds" && field !== "areas")
    return null;
  if (typeof place !== "number" || !Number.isInteger(place) || place < 0)
    return null;
  return { field, place };
}

/**
 * The key of the item the refusal is about. `sentKeys` are the keys of the list's items as they
 * were when it was sent, in order, so that an item moved or removed since is still found, or not
 * found (null) once it is gone, and the refusal then stays under Save.
 */
export function refusedKey(
  refusal: RefusalPlace | null,
  field: RefusalField,
  sentKeys: number[],
  nowKeys: number[],
): number | null {
  if (!refusal || refusal.field !== field) return null;
  const key = sentKeys[refusal.place];
  return key !== undefined && nowKeys.includes(key) ? key : null;
}
