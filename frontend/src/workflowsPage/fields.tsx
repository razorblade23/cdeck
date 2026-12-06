/**
 * The fields of the editor's panel. Each shows what the file's text says and writes what you type
 * back into it, so the text is the only draft there is.
 */
import { useId } from 'react'
import { addItem, removeItem, setText } from '../workflows/fieldEdits'
import { type Edit, type Path, whyNotEditable } from '../workflows/yamlEdit'
import { ReferenceTextarea } from './ReferenceTextarea'
import { useFieldEdits } from './useFieldEdits'

/** The file's text as you have it, and the way to change it. */
export type Source = { text: string; change: (text: string) => void; readOnly: boolean }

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
      {multiline ? (
        <ReferenceTextarea text={source.text} path={path} rows={4} {...props} />
      ) : (
        <input type="text" autoCapitalize="off" {...props} />
      )}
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
  /** The edits that take an item out, where those of `optional` don't do. */
  remove?: (index: number) => Edit[]
}

/** A list of texts of the file, each in a field of its own. */
export function ListField(props: ListProps) {
  const { source, path, label, item, values, optional, remove } = props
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
              edits.make(
                ...(remove?.(index) ?? [
                  removeItem(path, index, values.length, Boolean(optional)),
                ]),
              )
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

export function FieldProblem({ reason }: { reason: string | null }) {
  return reason && <small className="warning">{reason}</small>
}
