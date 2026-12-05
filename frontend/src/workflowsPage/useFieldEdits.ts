import { useRef, useState } from 'react'
import { typed, type Typing } from '../workflows/fieldEdits'
import { type Edit, editYaml } from '../workflows/yamlEdit'
import type { Source } from './fields'

/** Make edits from one field, keeping why one was refused. */
export function useFieldEdits(source: Source) {
  const held = useRef<Typing | null>(null)
  const [reason, setReason] = useState<string | null>(null)
  return {
    reason,
    /** A keystroke. */
    type(edit: Edit) {
      held.current = typed(held.current, source.text, edit)
      setReason(held.current.reason)
      if (held.current.made !== source.text) source.change(held.current.made)
    },
    /** A change made at once, such as by a button; true where it was made. */
    make(...edits: Edit[]) {
      const result = editYaml(source.text, ...edits)
      setReason(result.reason)
      if (result.text !== null && result.text !== source.text) source.change(result.text)
      return result.text !== null
    },
    /** You have left the field: what you type next is a change of its own. */
    done() {
      held.current = null
    },
  }
}
