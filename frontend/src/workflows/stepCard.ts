import { categoryName, type CategoryOrPlain } from '../tasks/noteCategory.ts'
import { guardLine, readGuard } from './guardEdits.ts'
import { checkFacts } from './mergeChecks.ts'
import { moreFields } from './stepFields.ts'
import { whenLine } from './stepWhen.ts'
import type { UsedBy } from './usedBy'
import type { StepKind, TreeStep, WrittenField } from './stepTree'

/** Step id -> the plain sentence the workflow check gave for it. */
export type Sentences = Readonly<Record<string, string>>

/** Step id -> the ids of the Steps whose output it reads, as the workflow check gave them. */
export type Reads = Readonly<Record<string, string[]>>

type Answer = { error: string | null; sentences: Sentences }

export type StepCardView = {
  kind: string
  /** What the card leads with: the check's sentence for the Step, or the kind's name before one. */
  sentence: string
  /** The ids of the Steps whose output it reads; none when it reads nothing. */
  reads: string[]
  facts: { label: string; value: string }[]
  /** What the Step's `when` asks, or null where it has none. */
  when: string | null
  /** What the Step's Guard says, or null where it has none. */
  guard: string | null
  /** The other fields the Step sets, which the card folds under More, each with its shape. */
  more: MoreField[]
}

/** A field under More: its key as written, its value cut short, and the value's shape. */
export type MoreField = { label: string } & Omit<WrittenField, 'key'>

export const KIND_LABELS:Record<StepKind, string> = {
  agent: 'Agent step',
  model: 'Model step',
  condition: 'Condition step',
  repeat: 'Repeat step',
  issue: 'Issue step',
  task: 'Task step',
  notify: 'Notify step',
  gate: 'Gate',
  delegate: 'Delegate step',
  join: 'Join step',
  combine: 'Combine step',
  merge: 'Merge step',
}

/** A Gate's answers, each with what it does to the open blocking findings where it says so. */
const answersShown = (names: string[], findings: string[]) =>
  names.map((name, i) => (findings[i] ? `${name} (findings: ${findings[i]})` : name))

const listed = (values: string[], empty: string) => values.join(', ') || empty

/** What a Step's card says besides its id: its kind and the essentials of that kind. */
export function stepCard(
  step: TreeStep,
  sentences: Sentences = {},
  reads: Reads = {},
): StepCardView {
  const kind = KIND_LABELS[step.kind]
  return {
    kind,
    sentence: sentences[step.id] || kind,
    reads: reads[step.id] ?? [],
    facts: essentials(step),
    when: whenLine(step),
    guard: ((guard) => (guard ? guardLine(guard) : null))(readGuard(step)),
    more: moreFields(step).map(({ key, ...field }) => ({ label: key, ...field })),
  }
}

/**
 * Whether an answer of the check is to be shown. Any answer replaces what was shown, a problem
 * included, as the check still describes the Steps it can read. One that did not answer, or found
 * text that does not parse (no sentences at all), leaves the last ones standing.
 */
function stands<A extends Answer>(answer: A | undefined): answer is A {
  return !!answer && !(answer.error !== null && Object.keys(answer.sentences).length === 0)
}

/** What the latest check that found the text valid said of each Step. */
export type StepFacts = { sentences: Sentences; reads: Reads; usedBy: UsedBy }

/** What to show after a check answered: what `pick` takes of the answer, or `previous` if it stands not. */
export function lastAnswer<A extends Answer, T>(
  previous: T,
  answer: A | undefined,
  pick: (answer: A) => T,
): T {
  return stands(answer) ? pick(answer) : previous
}

function essentials(step: TreeStep): StepCardView['facts'] {
  const fact = (label: string, value: string) => ({ label, value })
  switch (step.kind) {
    case 'agent':
      return [
        fact('Skill', step.skill || 'None'),
        fact('Changes files', step.changesFiles ? 'Yes' : 'No'),
        ...(step.verify ? [fact('Verify commands', step.verify.join('; ') || 'Not set')] : []),
      ]
    case 'model':
      return [
        fact('Backend', step.backend || 'Claude'),
      ]
    case 'condition':
      return [fact('Value', step.value || 'Not set')]
    case 'repeat':
      // The check's sentence and the heading of the body say how many Passes and what ends it.
      return []
    case 'issue':
      return [fact('Comments', step.comment ?? '')].filter((f) => f.value)
    case 'task':
      return [
        fact('Adds Labels', listed(step.add, '')),
        fact('Removes Labels', listed(step.remove, '')),
        fact('Note', step.note ?? ''),
        fact(
          'Category',
          step.category
            ? (categoryName(step.category as CategoryOrPlain) ?? step.category)
            : '',
        ),
        fact('Supersedes', step.supersedes === 'true' ? 'Earlier Notes of this Category' : ''),
      ].filter((f) => f.value)
    case 'notify':
      return [fact('Message', step.message || 'Not set')]
    case 'gate':
      return [
        fact('Message', step.message || 'Not set'),
        fact('Answers', listed(answersShown(step.answers, step.answerFindings ?? []), 'Not set')),
      ]
    case 'delegate':
      return [
        fact('Child Tasks from', step.tasks || 'Not set'),
        fact('Workflow', step.workflow || 'Not set'),
        fact('Approved by', step.approvedBy || 'Not set'),
        ...(step.resolve
          ? [fact('Conflicts', 'An Agent may resolve them, and no Gate follows')]
          : []),
      ]
    case 'join':
      return [fact('Waits for', step.delegate || 'Not set')]
    case 'combine':
      return [
        fact('Joins', step.join || 'Not set'),
        ...(step.resolve
          ? [fact('Conflicts', 'An Agent may resolve them, and a Gate then follows')]
          : []),
      ]
    case 'merge':
      return checkFacts(step).map(({ label, value }) => fact(label, value))
  }
}
