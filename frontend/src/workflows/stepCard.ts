import { moreFields } from './stepFields.ts'
import type { UsedBy } from './usedBy'
import type { StepKind, TreeStep } from './stepTree'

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
  /** The other fields the Step sets, which the card folds under More. */
  more: { label: string; value: string }[]
}

export const KIND_LABELS:Record<StepKind, string> = {
  agent: 'Agent step',
  model: 'Model step',
  condition: 'Condition step',
  issue: 'Issue step',
  task: 'Task step',
  notify: 'Notify step',
  gate: 'Gate',
  delegate: 'Delegate step',
  join: 'Join step',
  combine: 'Combine step',
  merge: 'Merge step',
}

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
    more: moreFields(step).map((field) => ({ label: field.key, value: field.value })),
  }
}

/**
 * Whether an answer of the check is to be shown. Any answer replaces what was shown, a problem
 * included, as the check still describes the Steps it can read. One that did not answer, or found
 * text that does not parse (no sentences at all), leaves the last ones standing.
 */
function stands(answer: Answer | undefined): answer is Answer {
  return !!answer && !(answer.error !== null && Object.keys(answer.sentences).length === 0)
}

/** The sentences to show after a check answered. */
export function lastSentences(previous: Sentences, answer: Answer | undefined): Sentences {
  return stands(answer) ? answer.sentences : previous
}

/** The Steps that read each Step, under the same rule as the sentences. */
export function lastUsedBy(
  previous: UsedBy,
  answer: (Answer & { used_by: UsedBy }) | undefined,
): UsedBy {
  return stands(answer) ? answer.used_by : previous
}

/** The reads to show after a check answered, under the same rule as the sentences. */
export function lastReads(
  previous: Reads,
  answer: (Answer & { reads: Reads }) | undefined,
): Reads {
  return stands(answer) ? answer.reads : previous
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
    case 'issue':
      return [fact('Comments', step.comment ?? '')].filter((f) => f.value)
    case 'task':
      return [
        fact('Adds Labels', listed(step.add, '')),
        fact('Removes Labels', listed(step.remove, '')),
        fact('Note', step.note ?? ''),
      ].filter((f) => f.value)
    case 'notify':
      return [fact('Message', step.message || 'Not set')]
    case 'gate':
      return [
        fact('Message', step.message || 'Not set'),
        fact('Answers', listed(step.answers, 'Not set')),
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
      return []
  }
}
