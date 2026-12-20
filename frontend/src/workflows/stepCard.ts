import { moreFields } from './stepFields.ts'
import type { StepKind, TreeStep } from './stepTree'

/** Step id -> the plain sentence the workflow check gave for it. */
export type Sentences = Readonly<Record<string, string>>

export type StepCardView = {
  kind: string
  /** What the card leads with: the check's sentence for the Step, or the kind's name before one. */
  sentence: string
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
export function stepCard(step: TreeStep, sentences: Sentences = {}): StepCardView {
  const kind = KIND_LABELS[step.kind]
  return {
    kind,
    sentence: sentences[step.id] || kind,
    facts: essentials(step),
    more: moreFields(step).map((field) => ({ label: field.key, value: field.value })),
  }
}

/**
 * The sentences to show after a check answered. Any answer replaces them, a problem
 * included, as the check still describes the Steps it can read. One that did not answer, or found
 * text that does not parse (no sentences at all), leaves the last ones standing.
 */
export function lastSentences(
  previous: Sentences,
  answer: { error: string | null; sentences: Sentences } | undefined,
): Sentences {
  if (!answer) return previous
  if (answer.error !== null && Object.keys(answer.sentences).length === 0) return previous
  return answer.sentences
}

function essentials(step: TreeStep): StepCardView['facts'] {
  const fact = (label: string, value: string) => ({ label, value })
  switch (step.kind) {
    case 'agent':
      return [
        fact('Skill', step.skill || 'None'),
        fact('Changes files', step.changesFiles ? 'Yes' : 'No'),
        ...(step.verify ? [fact('Verify commands', 'Edited in the YAML view')] : []),
      ]
    case 'model':
      return [
        fact('Backend', step.backend || 'Claude'),
      ]
    case 'condition':
      return [fact('Reads', step.value || 'Not set')]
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
