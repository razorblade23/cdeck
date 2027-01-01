/**
 * The settings of a Step that are about Notes (ADR-0084): which Notes an Agent or Model step is
 * given, and what a Task step makes of the Note it writes.
 */
import { useId } from 'react'
import { categoryName, type CategoryOrPlain } from '../tasks/noteCategory'
import {
  FILTERED_CATEGORIES,
  readNoteSettings,
  setCategory,
  setNarrowed,
  setSupersedes,
  WRITTEN_CATEGORIES,
} from '../workflows/noteSettings'
import type { Path } from '../workflows/yamlEdit'
import { ChoicesField } from './ChoiceFields'
import { ErrorAt, FieldProblem, type Source } from './Fields'
import { useControl } from './useFieldEdits'

/** The name of a Category, or the word itself where the file writes none there is. */
const name = (category: string) => categoryName(category as CategoryOrPlain) ?? category

/** `notes` of an Agent or Model step. */
export function NotesField({ source, path }: { source: Source; path: Path }) {
  const at = [...path, 'notes']
  const { edits, disabled, problem } = useControl(source, at)
  const { notes } = readNoteSettings(source.text, path)
  return (
    <div className="run-stack">
      <label className="side-panel-check">
        <input
          type="checkbox"
          checked={notes !== null}
          disabled={disabled}
          onChange={(e) => edits.make(setNarrowed(path, e.target.checked))}
        />
        Only Notes of some Categories
      </label>
      <small className="muted">
        For <code>{'{{ task }}'}</code> in this step. Your Notes and Carry-over Notes are always
        given, Superseded ones never.
      </small>
      {notes === null ? (
        <ErrorAt source={source} path={at} />
      ) : (
        <ChoicesField
          source={source}
          path={at}
          label="Categories given"
          options={[...FILTERED_CATEGORIES]}
          chosen={notes}
          name={name}
        />
      )}
      <FieldProblem reason={problem} />
    </div>
  )
}

/** `category` and `supersedes` of a Task step, which say what its Note is. */
export function NoteCategoryFields({ source, path }: { source: Source; path: Path }) {
  const id = useId()
  const at = [...path, 'category']
  const category = useControl(source, at)
  const supersedes = useControl(source, [...path, 'supersedes'])
  const written = readNoteSettings(source.text, path)
  const choices = [...new Set([...WRITTEN_CATEGORIES, written.category ?? ''])].filter(Boolean)
  return (
    <div className="run-stack">
      <label htmlFor={id}>Category of the Note</label>
      <select
        id={id}
        value={written.category ?? ''}
        disabled={category.disabled}
        onChange={(e) => category.edits.make(...setCategory(path, e.target.value))}
      >
        <option value="">Plain</option>
        {choices.map((choice) => (
          <option key={choice} value={choice}>
            {name(choice)}
          </option>
        ))}
      </select>
      <ErrorAt source={source} path={at} />
      <FieldProblem reason={category.problem} />
      {(written.category !== null || written.supersedes) && (
        <label className="side-panel-check">
          <input
            type="checkbox"
            checked={written.supersedes}
            disabled={supersedes.disabled}
            onChange={(e) => supersedes.edits.make(setSupersedes(path, e.target.checked))}
          />
          Supersedes earlier Notes of this Category
        </label>
      )}
      {written.supersedes && (
        <small className="muted">Those by Agents and cdeck. Never yours.</small>
      )}
      <ErrorAt source={source} path={[...path, 'supersedes']} />
      <FieldProblem reason={supersedes.problem} />
    </div>
  )
}
