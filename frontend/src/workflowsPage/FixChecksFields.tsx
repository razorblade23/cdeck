/**
 * The fields of a Merge step in the editor's panel: whether and how an Agent may fix the checks
 * that failed, with the rounds it has to do it.
 */
import { useId } from 'react'
import { readFixChecks, fixChecksPath, ROUNDS, setFixChecks, setFixChecksAgent, setRounds } from '../workflows/mergeStep'
import type { Path } from '../workflows/stepTree'
import { AgentBlock } from './AgentBlock'
import { ErrorAt, FieldProblem, type Source } from './Fields'
import { useControl } from './useFieldEdits'

/** The switch that writes `fix_checks:` or takes it out, and while it is there its settings. */
export function FixChecksFields({ source, path }: { source: Source; path: Path }) {
  const at = fixChecksPath(path)
  const fixing = readFixChecks(source.text, path)
  return (
    <AgentBlock
      source={source}
      at={at}
      block={fixing}
      legend="Failed checks"
      label="Let an Agent fix failed checks"
      note="Without it a failed check fails the step. With it an Agent fixes what failed and the step waits for every check again, for as many rounds as you give it."
      setOn={(on) => setFixChecks(path, on)}
      setAgent={(agent) => setFixChecksAgent(path, agent)}
    >
      {fixing && <RoundsPicker source={source} path={path} rounds={fixing.rounds} />}
    </AgentBlock>
  )
}

function RoundsPicker({ source, path, rounds }: { source: Source; path: Path; rounds: number }) {
  const id = useId()
  const at = [...fixChecksPath(path), 'rounds']
  const { edits, disabled, problem } = useControl(source, at)
  return (
    <div className="run-stack">
      <label htmlFor={id}>Rounds</label>
      <select
        id={id}
        value={String(rounds)}
        disabled={disabled}
        onChange={(e) => edits.make(setRounds(path, Number(e.target.value)))}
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
