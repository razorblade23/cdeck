/**
 * The editor of each kind of Step in the panel. A kind with one here is a kind whose card in the
 * tree can be tapped.
 */
import type { ComponentType } from 'react'
import type { StepKind } from '../workflows/stepTree'
import { GateFields, IssueFields, NotifyFields, type Props } from './stepFields'

export const STEP_EDITORS: { [K in StepKind]?: ComponentType<Props<K>> } = {
  notify: NotifyFields,
  gate: GateFields,
  issue: IssueFields,
}
