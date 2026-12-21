import { Fragment } from 'react'
import { Icon } from '../icons'
import { branchHeading, stepCountText } from '../workflows/branchHeading'
import { branchHolds, type PlacedError } from '../workflows/errorPlace'
import type { Reads, Sentences } from '../workflows/stepCard'
import type { AddableKind, PatternShape } from '../workflows/stepOps'
import type { Branch, StepList, TreeStep } from '../workflows/stepTree'
import { AddStep } from './AddStep'
import { StepCard } from './StepCard'
import type { Connection } from '../workflows/connections'

/** Which Step is open to be edited, the way to open one, and the way to add one to a list. */
export type Opening = {
  open: TreeStep | null
  onOpen: (step: TreeStep) => void
  /** The Step of the tree with this id, for a name in a card's Reads line. */
  find: (id: string) => TreeStep | null
  /** Add a Step at the end of a list, or give why not. */
  onAdd: (list: StepList, kind: AddableKind) => string | null
  /** Add a Pattern's Steps at the end of a list, or give why not. */
  onAddPattern: (list: StepList, pattern: PatternShape) => string | null
  /** Whether the file is being saved, when nothing is changed. */
  readOnly: boolean
}

/**
 * A list of Steps from top to bottom, a Condition's branches indented below its card. A branch's
 * list is given `condition`, the id of the Condition it belongs to: it says where an empty one
 * goes on, and its Add Step stands back.
 */
export function StepTree({
  list,
  condition,
  placed,
  opening,
  sentences,
  reads,
  connections,
}: {
  list: StepList
  condition?: string
  placed: PlacedError | null
  opening?: Opening
  sentences?: Sentences
  reads?: Reads
  /** The open Step's connections, by the id of the Step on the other end. */
  connections?: Readonly<Record<string, Connection[]>>
}) {
  return (
    <>
      {list.steps.length === 0 ? (
        <p className="muted step-none">
          {condition === undefined ? (
            'No Steps'
          ) : (
            <>
              No Steps: the Run goes on after <code>{condition}</code>.
            </>
          )}
        </p>
      ) : (
        <ol className="step-list">
          {list.steps.map((step, index) => (
            // By id, so that what you folded away moves with its Step. Where an id is written
            // twice, the later ones go by their place.
            <li key={list.steps.findIndex((s) => s.id === step.id) === index ? step.id : index}>
              <StepCard
                step={step}
                sentences={sentences}
                reads={reads}
                connections={connections?.[step.id]}
                error={placed?.step === step ? placed.message : null}
                open={opening?.open === step}
                onOpen={opening && (() => opening.onOpen(step))}
                onOpenRead={
                  opening &&
                  ((id) => {
                    const found = opening.find(id)
                    if (found) opening.onOpen(found)
                  })
                }
                canOpenRead={opening && ((id) => opening.find(id) !== null)}
              />
              {step.kind === 'condition' && step.branches.length > 0 && (
                <div className="step-branches">
                  {step.branches.map((branch) => (
                    <StepBranch
                      key={`${branch.otherwise} ${branch.name}`}
                      branch={branch}
                      condition={step.id}
                      value={step.value}
                      placed={placed}
                      opening={opening}
                      sentences={sentences}
                      reads={reads}
                      connections={connections}
                    />
                  ))}
                </div>
              )}
            </li>
          ))}
        </ol>
      )}
      {opening && (
        <AddStep
          label="Add Step"
          quiet={condition !== undefined}
          disabled={opening.readOnly}
          onAdd={(kind) => opening.onAdd(list, kind)}
          onAddPattern={(pattern) => opening.onAddPattern(list, pattern)}
        />
      )}
    </>
  )
}

/**
 * One case of a Condition, or its `otherwise`, which can be folded away: its heading says what it
 * tests and, folded, how many Steps it hides.
 */
function StepBranch({
  branch,
  condition,
  value,
  placed,
  opening,
  sentences,
  reads,
  connections,
}: {
  branch: Branch
  /** The id of the Condition it belongs to. */
  condition: string
  /** What the Condition tests, or null where it is not set. */
  value: string | null
  placed: PlacedError | null
  opening?: Opening
  sentences?: Sentences
  reads?: Reads
  /** The open Step's connections, by the id of the Step on the other end. */
  connections?: Readonly<Record<string, Connection[]>>
}) {
  const holdsError = placed?.step != null && branchHolds(branch, placed.step)
  return (
    <details className="step-branch" open>
      <summary>
        <span className="step-branch-name">
          {branchHeading(value, branch).map((part, index) =>
            part.code ? <code key={index}>{part.text}</code> : <Fragment key={index}>{part.text}</Fragment>,
          )}
          {holdsError && <span className="step-folded-problem"> (has the error)</span>}
        </span>{' '}
        <span className="step-branch-count">{stepCountText(branch)}</span>
        <Icon name="chevronDown" className="fold-chevron" />
      </summary>
      <StepTree
        list={branch}
        condition={condition}
        placed={placed}
        opening={opening}
        sentences={sentences}
        reads={reads}
        connections={connections}
      />
    </details>
  )
}
