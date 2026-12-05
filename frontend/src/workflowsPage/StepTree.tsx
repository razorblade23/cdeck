import { branchHolds, type PlacedError } from '../workflows/errorPlace'
import type { Branch, StepList } from '../workflows/stepTree'
import { StepCard } from './StepCard'

/** A list of Steps from top to bottom, a Condition's branches indented below its card. */
export function StepTree({ list, placed }: { list: StepList; placed: PlacedError | null }) {
  if (list.steps.length === 0) return <p className="muted step-none">No Steps</p>
  return (
    <ol className="step-list">
      {list.steps.map((step, index) => (
        <li key={index}>
          <StepCard step={step} error={placed?.step === step ? placed.message : null} />
          {step.kind === 'condition' &&
            step.branches.map((branch) => (
              <StepBranch
                key={`${branch.otherwise} ${branch.name}`}
                branch={branch}
                placed={placed}
              />
            ))}
        </li>
      ))}
    </ol>
  )
}

/** One case of a Condition, or its `otherwise`, which can be folded away. */
function StepBranch({ branch, placed }: { branch: Branch; placed: PlacedError | null }) {
  const holdsError = placed?.step != null && branchHolds(branch, placed.step)
  return (
    <details className="step-branch" open>
      <summary>
        {branch.otherwise ? <em>otherwise</em> : <code>{branch.name}</code>}
        {holdsError && <span className="step-folded-problem"> (has the error)</span>}
      </summary>
      <StepTree list={branch} placed={placed} />
    </details>
  )
}
