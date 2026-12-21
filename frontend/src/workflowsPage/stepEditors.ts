/**
 * The fields the editor's panel shows for each kind of Step.
 */
import type { ComponentType } from 'react'
import type { StepKind } from '../workflows/stepTree'
import { AgentFields } from './AgentFields'
import { CombineFields } from './CombineFields'
import { ConditionFields } from './ConditionFields'
import { ModelFields } from './ModelFields'
import { RepeatFields } from './RepeatFields'
import { DelegateFields, MergeFields, GateFields, JoinFields, IssueFields, NotifyFields, TaskFields, type Props } from './StepFields'

export const STEP_EDITORS: { [K in StepKind]: ComponentType<Props<K>> } = {
  agent: AgentFields,
  model: ModelFields,
  condition: ConditionFields,
  repeat: RepeatFields,
  notify: NotifyFields,
  gate: GateFields,
  issue: IssueFields,
  task: TaskFields,
  delegate: DelegateFields,
  join: JoinFields,
  combine: CombineFields,
  merge: MergeFields,
}
