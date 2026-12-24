/**
 * The `resolve:` of a Merge step in the editor's panel: whether and how an Agent may resolve a
 * Conflict with the default branch, with its rounds and the Verify commands that test the result.
 */
import { resolvePath, setResolve, setResolveAgent } from '../workflows/combineStep'
import { readMergeResolve } from '../workflows/mergeStep'
import type { Path } from '../workflows/stepTree'
import { AgentBlock } from './AgentBlock'
import { VerifyCommands } from './AgentFields'
import type { Source } from './Fields'
import { RoundsPicker } from './FixChecksFields'

/** The switch that writes `resolve:` or takes it out, and while it is there its settings. */
export function MergeResolveFields({ source, path }: { source: Source; path: Path }) {
  const at = resolvePath(path)
  const resolving = readMergeResolve(source.text, path)
  return (
    <AgentBlock
      source={source}
      at={at}
      block={resolving}
      legend="Conflicts"
      label="Let an Agent resolve Conflicts"
      note="Without it a Conflict with the default branch fails the step. With it an Agent resolves the Conflict, for as many rounds as you give it. The result is merged only if the Verify commands here or a GitHub check passed on it; otherwise the step is Skipped and you merge."
      setOn={(on) => setResolve(path, on)}
      setAgent={(agent) => setResolveAgent(path, agent)}
      after={
        <VerifyCommands
          source={source}
          path={at}
          modelLabel="Model for Verify rounds (the one above by default)"
        />
      }
    >
      {resolving && (
        <RoundsPicker source={source} path={path} block="resolve" rounds={resolving.rounds} />
      )}
    </AgentBlock>
  )
}
