/** The `rounds` of a block of a Merge step, in the editor's panel. */
import { useId } from 'react'
import type { BlockKey } from '../workflows/combineStep'
import { ROUNDS, setRounds } from '../workflows/mergeStep'
import type { Path } from '../workflows/stepTree'
import { ErrorAt, FieldProblem, type Source } from './Fields'
import { useControl } from './useFieldEdits'

type RoundsProps = { source: Source; path: Path; block: BlockKey; rounds: number }

/** The `rounds` of a block of a Merge step. */
export function RoundsPicker({ source, path, block, rounds }: RoundsProps) {
  const id = useId()
  const at = [...path, block, 'rounds']
  const { edits, disabled, problem } = useControl(source, at)
  return (
    <div className="run-stack">
      <label htmlFor={id}>Rounds</label>
      <select
        id={id}
        value={String(rounds)}
        disabled={disabled}
        onChange={(e) => edits.make(setRounds(path, Number(e.target.value), block))}
      >
        {ROUNDS.map((n) => (
          <option key={n} value={n}>
            {n}
          </option>
        ))}
        {/* A number the file names that is not offered is still shown, so that it can be seen. */}
        {!ROUNDS.includes(rounds) && <option value={rounds}>{rounds} (not offered)</option>}
      </select>
      <ErrorAt source={source} path={at} />
      <FieldProblem reason={problem} />
    </div>
  )
}
