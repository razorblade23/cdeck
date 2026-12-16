/**
 * The fields of the editor's panel. Each shows what the file's text says and writes what you type
 * back into it, so the text is the only draft there is.
 */
import { ProblemText } from '../workflows/ProblemText'
import { Fragment, useId, useState } from 'react'
import { errorAt, type PlacedError } from '../workflows/errorPlace'
import { addItem, removeItem, setText } from '../workflows/fieldEdits'
import type { Edit, Path } from '../workflows/yamlEdit'
import { ReferenceTextarea } from './ReferenceTextarea'
import { useControl } from './useFieldEdits'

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
  const { edits, disabled, problem } = useControl(source, path)
  const invalid = errorAt(source.error, path) !== null
  const errorId = useId()
  const props = {
    id,
    'aria-invalid': invalid || undefined,
    'aria-describedby': invalid ? errorId : undefined,
    value: value ?? '',
    readOnly: disabled,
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
      <FieldProblem reason={problem} />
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
  /** Where each item's text is written, where it is not the item itself. */
  textPaths?: Path[]
}

/** A list of texts of the file, each in a field of its own. */
export function ListField(props: ListProps) {
  const { source, path, label, item, values, optional, remove, textPaths } = props
  const { edits, disabled, problem } = useControl(source, path)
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
              readOnly={disabled}
              onChange={(e) =>
                edits.type(
                  setText(textPaths?.[index] ?? [...path, index], e.target.value, false),
                )
              }
              onBlur={edits.done}
            />
            <button
              type="button"
              aria-label={`Remove ${item.toLowerCase()} ${index + 1}`}
              disabled={disabled}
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
      <button type="button" disabled={disabled} onClick={() => edits.make(addItem(path))}>
        Add {item.toLowerCase()}
      </button>
      {found && invalidItem === null && <FieldError source={source} />}
      <FieldProblem reason={problem} />
    </fieldset>
  )
}

type NumberProps = {
  source: Source
  path: Path
  label: string
  /** What the file says, or null where it says nothing. */
  value: string | null
  inputMode?: 'numeric' | 'decimal'
  /** The edit that writes what is typed, or null where it is no number yet. */
  edit: (typed: string) => Edit | null
  /** What is said while it is none. */
  refusal: string
  /** Whether what is no number stays in the field when you leave it. */
  keep?: boolean
}

/** A number of the file. What isn't one yet stays in the field and out of the file. */
export function NumberField(props: NumberProps) {
  const { source, path, label, value, inputMode = 'decimal', edit, refusal, keep } = props
  const id = useId()
  const { edits, disabled, problem } = useControl(source, path)
  // What you have typed stays as typed, such as `2.` on the way to `2.5`.
  const [draft, setDraft] = useState<string | null>(null)
  const unwritten = draft !== null && edit(draft) === null
  return (
    <div className="run-stack">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="text"
        inputMode={inputMode}
        value={draft ?? value ?? ''}
        readOnly={disabled}
        onChange={(e) => {
          setDraft(e.target.value)
          const made = edit(e.target.value)
          if (made) edits.type(made)
        }}
        onBlur={() => {
          if (!(keep && unwritten)) setDraft(null)
          edits.done()
        }}
      />
      <ErrorAt source={source} path={path} />
      <FieldProblem reason={unwritten ? refusal : problem} />
    </div>
  )
}

/** The file's error, at the field it is about. */
export function FieldError({ id, source }: { id?: string; source: Source }) {
  return (
    <small id={id} className="workflow-problem">
      <ProblemText message={source.error?.message ?? ''} />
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
