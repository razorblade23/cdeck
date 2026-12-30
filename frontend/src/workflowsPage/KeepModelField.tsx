/**
 * The `keep_model` checkbox of an Agent or Model step, which stands beside its model.
 */
import { readKeepModel, setKeepModel } from '../workflows/keepModel'
import type { Path } from '../workflows/yamlEdit'
import { ErrorAt, FieldProblem, type Source } from './Fields'
import { useControl } from './useFieldEdits'

export function KeepModelField({ source, path }: { source: Source; path: Path }) {
  const { edits, disabled, problem } = useControl(source, [...path, 'keep_model'])
  return (
    <div className="run-stack">
      <label className="side-panel-check">
        <input
          type="checkbox"
          checked={readKeepModel(source.text, path)}
          disabled={disabled}
          // As typing, so that ticking it back leaves the file as it was.
          onChange={(e) => edits.type(setKeepModel(path, e.target.checked))}
          onBlur={edits.done}
        />
        Keep this model
      </label>
      <small className="muted">A model chosen at Dispatch doesn’t reach this step.</small>
      <ErrorAt source={source} path={[...path, 'keep_model']} />
      <FieldProblem reason={problem} />
    </div>
  )
}
