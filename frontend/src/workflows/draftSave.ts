/**
 * Saving an opened Draft: the usual save, and only once it has succeeded the Draft is discarded.
 * A refused save rejects before anything is discarded, so the Draft is kept (and the editor keeps
 * its text). A Draft that can't be discarded does not undo the save: the file is written, and
 * what went wrong is given back to be shown.
 */
export async function saveThenDiscard<T>(
  save: () => Promise<T>,
  discard: () => Promise<void>,
): Promise<{ written: T; discardFailure: string | null }> {
  const written = await save();
  try {
    await discard();
    return { written, discardFailure: null };
  } catch (failure) {
    return {
      written,
      discardFailure:
        failure instanceof Error ? failure.message : String(failure),
    };
  }
}
