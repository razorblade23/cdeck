import { Fragment, type ReactNode } from 'react'
import { Icon } from '../icons'
import { branchHeading, type HeadingPart, repeatHeading, stepCountText } from '../workflows/branchHeading'
import { addableKinds } from '../workflows/repeatEdits'
import { branchHolds, type PlacedError } from '../workflows/errorPlace'
import type { Reads, Sentences } from '../workflows/stepCard'
import { ADDABLE, type AddableKind, type PatternShape } from '../workflows/stepOps'
import { type Branch, branchesOf, type StepList, type TreeStep } from '../workflows/stepTree'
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
  /** Whether the file is version 2, which alone has a Repeat. */
  version2: boolean
}

/**
 * A list of Steps from top to bottom, a Condition's branches or a Repeat's body indented below its
 * card. A branch's list is given `condition`, the id of the Condition or Repeat it belongs to: it
 * says where an empty one goes on, and its Add Step stands back. `inRepeat` is set on the body of a
 * Repeat and on whatever stands in it: Add Step there offers only what a body allows.
 */
export function StepTree({
  list,
  condition,
  inRepeat = false,
  emptyNote,
  placed,
  opening,
  sentences,
  reads,
  connections,
}: {
  list: StepList
  condition?: string
  inRepeat?: boolean
  /** What an empty list says, where it is not the Condition's: the Repeat's body. */
  emptyNote?: ReactNode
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
            (emptyNote ?? (
              <>
                No Steps: the Run goes on after <code>{condition}</code>.
              </>
            ))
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
              {branchesOf(step).length > 0 && (
                <div className="step-branches">
                  {branchesOf(step).map((branch) => (
                    <StepBranch
                      key={`${branch.otherwise} ${branch.name}`}
                      branch={branch}
                      condition={step.id}
                      inRepeat={inRepeat || step.kind === 'repeat'}
                      repeat={step.kind === 'repeat'}
                      heading={
                        step.kind === 'repeat'
                          ? repeatHeading(step)
                          : branchHeading(step.kind === 'condition' ? step.value : null, branch)
                      }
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
          kinds={addableKinds(ADDABLE, { version2: opening.version2, inRepeat })}
          patterns={!inRepeat}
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
  inRepeat,
  repeat,
  heading,
  placed,
  opening,
  sentences,
  reads,
  connections,
}: {
  branch: Branch
  /** The id of the Condition or Repeat it belongs to. */
  condition: string
  /** Whether it is in a Repeat's body, or is one. */
  inRepeat: boolean
  /** Whether it is the body of a Repeat. */
  repeat: boolean
  /** What it is, as a sentence: what the Condition tests there, or when the Repeat ends. */
  heading: HeadingPart[]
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
          {heading.map((part, index) =>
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
        inRepeat={inRepeat}
        emptyNote={
          repeat ? (
            <>
              No Steps: add the Steps each Pass of <code>{condition}</code> runs.
            </>
          ) : undefined
        }
        placed={placed}
        opening={opening}
        sentences={sentences}
        reads={reads}
        connections={connections}
      />
    </details>
  )
}
