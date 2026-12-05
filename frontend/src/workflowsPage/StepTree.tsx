import type { Branch, StepList, TreeStep } from '../workflows/stepTree'
import { StepCard } from './StepCard'
import { STEP_EDITORS } from './stepEditors'

/** Which Step is open to be edited, and the way to open one. */
export type Opening = { open: TreeStep | null; onOpen: (step: TreeStep) => void }

/** A list of Steps from top to bottom, a Condition's branches indented below its card. */
export function StepTree({ list, opening }: { list: StepList; opening?: Opening }) {
  if (list.steps.length === 0) return <p className="muted step-none">No Steps</p>
  return (
    <ol className="step-list">
      {list.steps.map((step, index) => (
        <li key={index}>
          <StepCard
            step={step}
            open={opening?.open === step}
            onOpen={opening && STEP_EDITORS[step.kind] && (() => opening.onOpen(step))}
          />
          {step.kind === 'condition' &&
            step.branches.map((branch) => (
              <StepBranch
                key={`${branch.otherwise} ${branch.name}`}
                branch={branch}
                opening={opening}
              />
            ))}
        </li>
      ))}
    </ol>
  )
}

/** One case of a Condition, or its `otherwise`, which can be folded away. */
function StepBranch({ branch, opening }: { branch: Branch; opening?: Opening }) {
  return (
    <details className="step-branch" open>
      <summary>{branch.otherwise ? <em>otherwise</em> : <code>{branch.name}</code>}</summary>
      <StepTree list={branch} opening={opening} />
    </details>
  )
}
