import { useRef, useState } from 'react'
import { type Naming, typed, typedName, type Typing } from '../workflows/fieldEdits'
import { type Edit, editYaml, type Path, whyNotEditable } from '../workflows/yamlEdit'
import type { Source } from './Fields'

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

/** A field's edits, and whether what is at `path` can be changed here. */
export function useControl(source: Source, path: Path) {
  const edits = useFieldEdits(source)
  const blocked = whyNotEditable(source.text, path)
  return {
    edits,
    /** Why it can't be changed here, or null where it can. */
    blocked,
    disabled: source.readOnly || blocked !== null,
    problem: blocked ?? edits.reason,
  }
}

/** The field of a name that other parts of the file go by, written as you type it. */
export function useNameField(
  source: Source,
  name: string,
  rename: (before: string, from: string, to: string) => Edit[] | string,
) {
  const held = useRef<Naming | null>(null)
  // What stands in the field, and the name the file then has: of another, it is not shown.
  const [draft, setDraft] = useState<{ typed: string; of: string; reason: string | null } | null>(
    null,
  )
  const shown = draft?.of === name ? draft : null
  return {
    value: shown?.typed ?? name,
    /** Why the file doesn't have what stands in the field. */
    reason: shown?.reason ? `${shown.reason} The file keeps \`${name}\`.` : null,
    type(value: string) {
      const made = typedName(held.current, source.text, name, value, rename)
      held.current = made
      setDraft({ typed: value, of: made.name, reason: made.reason })
      if (made.made !== source.text) source.change(made.made)
    },
    done() {
      held.current = null
      if (!shown?.reason) setDraft(null)
    },
  }
}
