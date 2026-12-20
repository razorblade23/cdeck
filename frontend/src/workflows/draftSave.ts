/** What a save of an opened Draft came to, besides the file written. */
export type DraftSaved<T> = {
  written: T
  /** Why the Draft could not be discarded, if it could not; the save stands. */
  discardFailure: string | null
  /** A newer Draft of the file had arrived meanwhile: it was kept, and is still waiting. */
  newerDraft: boolean
}

/** Shown after a save that left a newer Draft in place. */
export const NEWER_DRAFT_NOTICE = 'Saved. A newer Draft arrived meanwhile; it is still waiting.'

/**
 * Saving an opened Draft: the usual save, and only once it has succeeded the Draft is discarded,
 * that Draft alone: a newer one that arrived meanwhile (`draft_replaced`) is kept. A refused save
 * rejects before anything is discarded, so the Draft is kept (and the editor keeps its text). A
 * Draft that can't be discarded does not undo the save: the file is written, and what went wrong
 * is given back to be shown.
 */
export async function saveThenDiscard<T>(
  save: () => Promise<T>,
  discard: () => Promise<void>,
): Promise<DraftSaved<T>> {
  const written = await save()
  try {
    await discard()
    return { written, discardFailure: null, newerDraft: false }
  } catch (failure) {
    if ((failure as { reason?: string } | null)?.reason === 'draft_replaced') {
      return { written, discardFailure: null, newerDraft: true }
    }
    return {
      written,
      discardFailure: failure instanceof Error ? failure.message : String(failure),
      newerDraft: false,
    }
  }
}
