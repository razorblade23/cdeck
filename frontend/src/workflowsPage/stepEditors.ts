/**
 * The fields the editor's panel shows for each kind of Step.
 */
import type { ComponentType } from 'react'
import type { StepKind } from '../workflows/stepTree'
import { AgentFields } from './AgentFields'
import { ConditionFields } from './ConditionFields'
import { GateFields, IssueFields, NotifyFields, type Props } from './StepFields'

export const STEP_EDITORS: { [K in StepKind]: ComponentType<Props<K>> } = {
  agent: AgentFields,
  condition: ConditionFields,
  notify: NotifyFields,
  gate: GateFields,
  issue: IssueFields,
}
