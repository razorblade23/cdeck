/**
 * The editor of each kind of Step's fields in the panel. A kind without one here has its fields
 * edited in the YAML view.
 */
import type { ComponentType } from 'react'
import type { StepKind } from '../workflows/stepTree'
import { ConditionFields } from './conditionFields'
import { GateFields, IssueFields, NotifyFields, type Props } from './stepFields'

export const STEP_EDITORS: { [K in StepKind]?: ComponentType<Props<K>> } = {
  condition: ConditionFields,
  notify: NotifyFields,
  gate: GateFields,
  issue: IssueFields,
}
