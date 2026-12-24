/**
 * The fields of a Merge step in the editor's panel: whether and how an Agent may fix the checks
 * that failed, with the rounds it has to do it.
 */
import { readFixChecks, fixChecksPath, setFixChecks, setFixChecksAgent } from '../workflows/mergeStep'
import type { Path } from '../workflows/stepTree'
import { AgentBlock } from './AgentBlock'
import type { Source } from './Fields'
import { RoundsPicker } from './RoundsPicker'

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
      {fixing && <RoundsPicker source={source} path={path} block="fix_checks" rounds={fixing.rounds} />}
    </AgentBlock>
  )
}
