/**
 * The fields of the editor's panel. Each shows what the file's text says and writes what you type
 * back into it, so the text is the only draft there is.
 */
import { useId, useRef, useState } from 'react'
import { addItem, removeItem, setText, typed, type Typing } from '../workflows/fieldEdits'
import { type Edit, editYaml, type Path, whyNotEditable } from '../workflows/yamlEdit'

/** The file's text as you have it, and the way to change it. */
export type Source = { text: string; change: (text: string) => void; readOnly: boolean }

/** Make edits from one field, keeping why one was refused. */
function useFieldEdits(source: Source) {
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
    /** A change made at once, such as by a button. */
    make(edit: Edit) {
      const result = editYaml(source.text, edit)
      setReason(result.reason)
      if (result.text !== null) source.change(result.text)
    },
    /** You have left the field: what you type next is a change of its own. */
    done() {
      held.current = null
    },
  }
}

type TextProps = {
  source: Source
  path: Path
  label: string
  /** What the file says, or null where it says nothing. */
  value: string | null
  optional?: boolean
  multiline?: boolean
}

/** One text of the file. */
export function TextField({ source, path, label, value, optional, multiline }: TextProps) {
  const id = useId()
  const edits = useFieldEdits(source)
  const blocked = whyNotEditable(source.text, path)
  const props = {
    id,
    value: value ?? '',
    readOnly: source.readOnly || blocked !== null,
    onChange: (e: { target: { value: string } }) =>
      edits.type(setText(path, e.target.value, Boolean(optional))),
    onBlur: edits.done,
  }
  return (
    <div className="run-stack">
      <label htmlFor={id}>{label}</label>
      {multiline ? <textarea rows={4} {...props} /> : <input type="text" {...props} />}
      <FieldProblem reason={blocked ?? edits.reason} />
    </div>
  )
}

type ListProps = {
  source: Source
  path: Path
  label: string
  /** What one item is called. */
  item: string
  values: string[]
  /** Whether the list is left out of the file when it has no items. */
  optional?: boolean
}

/** A list of texts of the file, each in a field of its own. */
export function ListField({ source, path, label, item, values, optional }: ListProps) {
  const edits = useFieldEdits(source)
  const blocked = whyNotEditable(source.text, path)
  const readOnly = source.readOnly || blocked !== null
  return (
    <fieldset className="side-panel-list">
      <legend>{label}</legend>
      {values.map((value, index) => (
        <div key={index} className="side-panel-item">
          <input
            type="text"
            aria-label={`${item} ${index + 1}`}
            autoCapitalize="off"
            value={value}
            readOnly={readOnly}
            onChange={(e) => edits.type(setText([...path, index], e.target.value, false))}
            onBlur={edits.done}
          />
          <button
            type="button"
            aria-label={`Remove ${item.toLowerCase()} ${index + 1}`}
            disabled={readOnly}
            onClick={() =>
              edits.make(removeItem(path, index, values.length, Boolean(optional)))
            }
          >
            ✕
          </button>
        </div>
      ))}
      <button type="button" disabled={readOnly} onClick={() => edits.make(addItem(path))}>
        Add {item.toLowerCase()}
      </button>
      <FieldProblem reason={blocked ?? edits.reason} />
    </fieldset>
  )
}

function FieldProblem({ reason }: { reason: string | null }) {
  return reason && <small className="warning">{reason}</small>
}
