import { branchHolds, type PlacedError } from '../workflows/errorPlace'
import type { Sentences } from '../workflows/stepCard'
import type { AddableKind } from '../workflows/stepOps'
import type { Branch, StepList, TreeStep } from '../workflows/stepTree'
import { AddStep } from './AddStep'
import { StepCard } from './StepCard'

/** Which Step is open to be edited, the way to open one, and the way to add one to a list. */
export type Opening = {
  open: TreeStep | null
  onOpen: (step: TreeStep) => void
  /** Add a Step at the end of a list, or give why not. */
  onAdd: (list: StepList, kind: AddableKind) => string | null
  /** Whether the file is being saved, when nothing is changed. */
  readOnly: boolean
}

/** A list of Steps from top to bottom, a Condition's branches indented below its card. */
export function StepTree({
  list,
  placed,
  opening,
  sentences,
}: {
  list: StepList
  placed: PlacedError | null
  opening?: Opening
  sentences?: Sentences
}) {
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
                sentences={sentences}
                error={placed?.step === step ? placed.message : null}
                open={opening?.open === step}
                onOpen={opening && (() => opening.onOpen(step))}
              />
              {step.kind === 'condition' &&
                step.branches.map((branch) => (
                  <StepBranch
                    key={`${branch.otherwise} ${branch.name}`}
                    branch={branch}
                    placed={placed}
                    opening={opening}
                    sentences={sentences}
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
function StepBranch({
  branch,
  placed,
  opening,
  sentences,
}: {
  branch: Branch
  placed: PlacedError | null
  opening?: Opening
  sentences?: Sentences
}) {
  const holdsError = placed?.step != null && branchHolds(branch, placed.step)
  return (
    <details className="step-branch" open>
      <summary>
        {branch.otherwise ? <em>otherwise</em> : <code>{branch.name}</code>}
        {holdsError && <span className="step-folded-problem"> (has the error)</span>}
      </summary>
      <StepTree list={branch} placed={placed} opening={opening} sentences={sentences} />
    </details>
  )
}
