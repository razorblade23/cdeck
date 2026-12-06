/**
 * The fields of the editor's panel. Each shows what the file's text says and writes what you type
 * back into it, so the text is the only draft there is.
 */
import { Fragment, useId } from 'react'
import { errorAt, type PlacedError } from '../workflows/errorPlace'
import { addItem, removeItem, setText } from '../workflows/fieldEdits'
import { type Edit, type Path, whyNotEditable } from '../workflows/yamlEdit'
import { ReferenceTextarea } from './ReferenceTextarea'
import { useFieldEdits } from './useFieldEdits'

/** The file's text as you have it, the way to change it, and the error the open panel is about. */
export type Source = {
  text: string
  change: (text: string) => void
  readOnly: boolean
  error: PlacedError | null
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
  const invalid = errorAt(source.error, path) !== null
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
      {multiline ? (
        <ReferenceTextarea text={source.text} path={path} rows={4} {...props} />
      ) : (
        <input type="text" autoCapitalize="off" {...props} />
      )}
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
  /** The edits that take an item out, where those of `optional` don't do. */
  remove?: (index: number) => Edit[]
}

/** A list of texts of the file, each in a field of its own. */
export function ListField(props: ListProps) {
  const { source, path, label, item, values, optional, remove } = props
  const edits = useFieldEdits(source)
  const blocked = whyNotEditable(source.text, path)
  const readOnly = source.readOnly || blocked !== null
  const found = errorAt(source.error, path)
  // The item the error is about; one about the list, or an item not shown, is said below it all.
  const at = found?.item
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
          {index === invalidItem && <FieldError id={errorId} source={source} />}
        </Fragment>
      ))}
      <button type="button" disabled={readOnly} onClick={() => edits.make(addItem(path))}>
        Add {item.toLowerCase()}
      </button>
      {found && invalidItem === null && <FieldError source={source} />}
      <FieldProblem reason={blocked ?? edits.reason} />
    </fieldset>
  )
}

/** The file's error, at the field it is about. */
export function FieldError({ id, source }: { id?: string; source: Source }) {
  return (
    <small id={id} className="workflow-problem">
      {source.error?.message}
    </small>
  )
}

/** The file's error, where the field at `path` is the one to show it. */
export function ErrorAt({ source, path }: { source: Source; path: Path }) {
  return errorAt(source.error, path) && <FieldError source={source} />
}

export function FieldProblem({ reason }: { reason: string | null }) {
  return reason && <small className="warning">{reason}</small>
}
