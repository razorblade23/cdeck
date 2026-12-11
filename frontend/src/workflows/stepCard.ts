import type { StepKind, TreeStep } from './stepTree'

export type StepCardView = { kind: string; facts: { label: string; value: string }[] }

export const KIND_LABELS:Record<StepKind, string> = {
  agent: 'Agent step',
  model: 'Model step',
  condition: 'Condition step',
  issue: 'Issue step',
  notify: 'Notify step',
  gate: 'Gate',
}

const listed = (values: string[], empty: string) => values.join(', ') || empty

/** What a Step's card says besides its id: its kind and the essentials of that kind. */
export function stepCard(step: TreeStep): StepCardView {
  return { kind: KIND_LABELS[step.kind], facts: essentials(step) }
}

function essentials(step: TreeStep): StepCardView['facts'] {
  const fact = (label: string, value: string) => ({ label, value })
  switch (step.kind) {
    case 'agent':
      return [
        fact('Skill', step.skill || 'None'),
        fact('Changes files', step.changesFiles ? 'Yes' : 'No'),
        fact('Grants', listed(step.grants, 'None')),
      ]
    case 'model':
      return [
        fact('Backend', step.backend || 'Claude'),
        ...(step.model ? [fact('Model', step.model)] : []),
      ]
    case 'condition':
      return [fact('Reads', step.value || 'Not set')]
    case 'issue':
      return [
        fact('Adds labels', listed(step.add, '')),
        fact('Removes labels', listed(step.remove, '')),
        fact('Comments', step.comment ?? ''),
      ].filter((f) => f.value)
    case 'notify':
      return [fact('Message', step.message || 'Not set')]
    case 'gate':
      return [
        fact('Message', step.message || 'Not set'),
        fact('Answers', listed(step.answers, 'Not set')),
      ]
  }
}
