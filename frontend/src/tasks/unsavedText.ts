import { useEffect, useState } from 'react'

/** Counts the fields of a Task that hold text not saved yet, for closing it to ask about. */
export type UnsavedText = {
  /** Says that a field holds some, until the returned function is called. */
  report: () => () => void
  any: () => boolean
}

function createUnsavedText(): UnsavedText {
  const fields = new Set<symbol>()
  return {
    report: () => {
      const field = Symbol('field')
      fields.add(field)
      return () => void fields.delete(field)
    },
    any: () => fields.size > 0,
  }
}

export function useUnsavedText(): UnsavedText {
  const [unsavedText] = useState(createUnsavedText)
  return unsavedText
}

/** Reports a field's text while it is `unsaved`, if there is anyone to `report` it to. */
export function useReportUnsaved(unsaved: boolean, report: UnsavedText['report'] | undefined) {
  useEffect(() => {
    if (unsaved) return report?.()
  }, [unsaved, report])
}
