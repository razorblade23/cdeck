/**
 * The fields of the editor's panel. Each shows what the file's text says and writes what you type
 * back into it, so the text is the only draft there is.
 */
import { Fragment, useId, useRef, useState } from 'react'
import { errorWithin, type PlacedError } from '../workflows/errorPlace'
import { addItem, removeItem, setText, typed, type Typing } from '../workflows/fieldEdits'
import { type Edit, editYaml, type Path, whyNotEditable } from '../workflows/yamlEdit'

/** The file's text as you have it, the way to change it, and the error of the open Step. */
export type Source = {
  text: string
  change: (text: string) => void
  readOnly: boolean
  error: PlacedError | null
}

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
  const invalid = errorWithin(source.error, path) !== null
  const errorId = useId()
  const props = {
    id,
    'aria-invalid': invalid || undefined,
    'aria-describedby': invalid ? errorId : undefined,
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
      {invalid && <FieldError id={errorId} source={source} />}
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
  const within = errorWithin(source.error, path)
  // The item the error is about; one about the list, or an item not shown, is said below it all.
  const [at] = within ?? []
  const invalidItem = typeof at === 'number' && at < values.length ? at : null
  const errorId = useId()
  return (
    <fieldset className="side-panel-list">
      <legend>{label}</legend>
      {values.map((value, index) => (
        <Fragment key={index}>
          <div className="side-panel-item">
            <input
              type="text"
              aria-invalid={index === invalidItem || undefined}
              aria-describedby={index === invalidItem ? errorId : undefined}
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
          {index === invalidItem && <FieldError id={errorId} source={source} />}
        </Fragment>
      ))}
      <button type="button" disabled={readOnly} onClick={() => edits.make(addItem(path))}>
        Add {item.toLowerCase()}
      </button>
      {within && invalidItem === null && <FieldError source={source} />}
      <FieldProblem reason={blocked ?? edits.reason} />
    </fieldset>
  )
}

/** The file's error, at the field it is about. */
function FieldError({ id, source }: { id?: string; source: Source }) {
  return (
    <small id={id} className="workflow-problem">
      {source.error?.message}
    </small>
  )
}

function FieldProblem({ reason }: { reason: string | null }) {
  return reason && <small className="warning">{reason}</small>
}
