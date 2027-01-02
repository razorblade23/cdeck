import type { SaveBarWords } from '../SaveBar'

/**
 * What Edit project's save bar shows and allows. An opened Draft can be saved though it changes
 * nothing, as the save is what discards it.
 */
export function saveBarState(form: {
  /** The form holds a change that is not saved. */
  unsaved: boolean
  /** Its lists were opened from a Draft that is still waiting. */
  draftOpened: boolean
  /** A Draft is being read, which is about to replace the lists. */
  opening: boolean
  saving: boolean
  /** A save has gone through since the form opened. */
  saved: boolean
  /** The last save was refused. */
  refused: boolean
}): { canSave: boolean; words: SaveBarWords | null; canCancel: boolean; refusalOver: boolean } {
  const something = form.unsaved || form.draftOpened
  const words = form.unsaved
    ? 'unsaved'
    : form.saved && !form.draftOpened && !form.refused
      ? 'saved'
      : null
  return {
    canSave: something && !form.saving && !form.opening,
    words: form.saving ? null : words,
    canCancel: something && !form.saving,
    // The refused changes were undone by hand, so there is nothing left that it is about.
    refusalOver: form.refused && !something && !form.saving,
  }
}
