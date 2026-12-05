import type { Branch, StepKind, StepList, TreeStep } from '../workflows/stepTree'
import { AddStep } from './AddStep'
import { StepCard } from './StepCard'

/** Which Step is open to be edited, the way to open one, and the way to add one to a list. */
export type Opening = {
  open: TreeStep | null
  onOpen: (step: TreeStep) => void
  /** Add a Step at the end of a list, or give why not. */
  onAdd: (list: StepList, kind: StepKind) => string | null
  /** Whether the file is being saved, when nothing is changed. */
  readOnly: boolean
}

/** A list of Steps from top to bottom, a Condition's branches indented below its card. */
export function StepTree({ list, opening }: { list: StepList; opening?: Opening }) {
  return (
    <>
      {list.steps.length === 0 ? (
        <p className="muted step-none">No Steps</p>
      ) : (
        <ol className="step-list">
          {list.steps.map((step, index) => (
            // By id, so that what you folded away moves with its Step. Where an id is written
            // twice, the later ones go by their place.
            <li key={list.steps.findIndex((s) => s.id === step.id) === index ? step.id : index}>
              <StepCard
                step={step}
                open={opening?.open === step}
                onOpen={opening && (() => opening.onOpen(step))}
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
      )}
      {opening && (
        <AddStep
          label="Add Step"
          disabled={opening.readOnly}
          onAdd={(kind) => opening.onAdd(list, kind)}
        />
      )}
    </>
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
