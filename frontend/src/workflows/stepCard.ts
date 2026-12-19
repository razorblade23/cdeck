import type { StepKind, TreeStep } from './stepTree'

export type StepCardView = { kind: string; facts: { label: string; value: string }[] }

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
        ...(step.verify ? [fact('Verify commands', 'Edited in the YAML view')] : []),
      ]
    case 'model':
      return [
        fact('Backend', step.backend || 'Claude'),
        ...(step.model ? [fact('Model', step.model)] : []),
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
