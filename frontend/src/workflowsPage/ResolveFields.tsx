/**
 * The switch that writes a step's `resolve:` or takes it out, and while it is there its four
 * settings. A Combine step and a Delegate step share it; only the note under the switch differs.
 */
import { readResolve, resolvePath, setResolve, setResolveAgent } from '../workflows/combineStep'
import type { Path } from '../workflows/stepTree'
import { AgentBlock } from './AgentBlock'
import type { Source } from './Fields'

export function ResolveFields({
  source,
  path,
  note,
}: {
  source: Source
  path: Path
  /** What happens with and without it, for this kind of step. */
  note: string
}) {
  return (
    <AgentBlock
      source={source}
      at={resolvePath(path)}
      block={readResolve(source.text, path)}
      legend="Conflicts"
      label="Let an Agent resolve Conflicts"
      note={note}
      setOn={(on) => setResolve(path, on)}
      setAgent={(agent) => setResolveAgent(path, agent)}
    />
  )
}
