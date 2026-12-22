/** A mapping of the file from variable names to texts, each entry in a field of its own. */
import { useId, useState } from 'react'
import { removeItem } from '../workflows/fieldEdits'
import { addVariable } from '../workflows/settings'
import { type Path, whyNotEditable } from '../workflows/yamlEdit'
import { ErrorAt, FieldProblem, type Source, TextField } from './Fields'
import { useFieldEdits } from './useFieldEdits'

export function VariablesField({
  source,
  path,
  label,
  hint,
  entries,
}: {
  source: Source
  /** Where the mapping is in the file; it goes with its last entry. */
  path: Path
  label: string
  hint: string
  entries: { key: string; value: string }[]
}) {
  const edits = useFieldEdits(source)
  const [added, setAdded] = useState('')
  const id = useId()
  const taken = entries.some((entry) => entry.key === added)
  return (
    <fieldset className="side-panel-list">
      <legend>{label}</legend>
      <small className="muted">{hint}</small>
      {entries.map((entry) => (
        <div key={entry.key} className="side-panel-item">
          <TextField
            source={source}
            path={[...path, entry.key]}
            label={entry.key}
            value={entry.value}
          />
          <button
            type="button"
            aria-label={`Remove ${entry.key}`}
            disabled={source.readOnly || whyNotEditable(source.text, path) !== null}
            onClick={() => edits.make(removeItem(path, entry.key, entries.length, true))}
          >
            ✕
          </button>
        </div>
      ))}
      <label htmlFor={id}>New variable&apos;s name</label>
      <div className="side-panel-item">
        <input
          id={id}
          type="text"
          autoCapitalize="off"
          autoCorrect="off"
          value={added}
          readOnly={source.readOnly}
          onChange={(e) => setAdded(e.target.value)}
        />
        <button
          type="button"
          disabled={source.readOnly || added === '' || taken}
          onClick={() => {
            if (edits.make(addVariable(path, added))) setAdded('')
          }}
        >
          Add variable
        </button>
      </div>
      <ErrorAt source={source} path={path} />
      <FieldProblem reason={taken ? `There is already \`${added}\`.` : edits.reason} />
    </fieldset>
  )
}
