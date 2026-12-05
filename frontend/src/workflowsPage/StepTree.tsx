import type { Branch, StepList } from '../workflows/stepTree'
import { StepCard } from './StepCard'

/** A list of Steps from top to bottom, a Condition's branches indented below its card. */
export function StepTree({ list }: { list: StepList }) {
  if (list.steps.length === 0) return <p className="muted step-none">No Steps</p>
  return (
    <ol className="step-list">
      {list.steps.map((step, index) => (
        <li key={index}>
          <StepCard step={step} />
          {step.kind === 'condition' &&
            step.branches.map((branch) => (
              <StepBranch key={`${branch.otherwise} ${branch.name}`} branch={branch} />
            ))}
        </li>
      ))}
    </ol>
  )
}

/** One case of a Condition, or its `otherwise`, which can be folded away. */
function StepBranch({ branch }: { branch: Branch }) {
  return (
    <details className="step-branch" open>
      <summary>{branch.otherwise ? <em>otherwise</em> : <code>{branch.name}</code>}</summary>
      <StepTree list={branch} />
    </details>
  )
}
