import { useAgents } from '../agents/api'
import { installedAgents } from '../agents/agents'
import { useModels } from './api'
import { ChoicePicker } from './ChoicePicker'
import {
  dispatchOptionValue,
  dispatchPickerGroups,
  fromDispatchOptionValue,
  fromOptionValue,
  optionValue,
  startPickerGroups,
  type DispatchModel,
} from './modelChoices'

const loadProblem = (error: Error | null) =>
  error && `Could not load the models: ${error.message}`

/** Which installed Agent to Start with, the default one first chosen. Nothing if only one is. */
export function AgentPicker({
  value,
  onChange,
  disabled,
}: {
  value: string | null
  onChange: (agent: string) => void
  disabled?: boolean
}) {
  const installed = installedAgents(useAgents().data)
  if (installed.length < 2) return null
  const options = installed.map((agent) => ({ value: agent.key, label: agent.display_name }))
  return (
    <ChoicePicker
      label="Agent"
      groups={[{ key: '', heading: null, options }]}
      value={value ?? ''}
      onChange={onChange}
      disabled={disabled}
    />
  )
}

type Props = {
  /** The chosen model's id, or null for the default. */
  value: string | null
  onChange: (model: string | null) => void
  disabled?: boolean
  /** The key of the Agent whose models to offer. */
  agent: string
}

/**
 * Which model to start with, chosen from those of the `agent`, Default first. It shows the current
 * choice, such as "Model: Default (Opus)", and remembers nothing: the caller holds the choice.
 */
export function ModelPicker({ value, onChange, disabled, agent }: Props) {
  const models = useModels()
  return (
    <ChoicePicker
      label="Model"
      groups={startPickerGroups(models.data, agent, value)}
      value={optionValue(value)}
      onChange={(next) => onChange(fromOptionValue(next))}
      disabled={disabled}
      problem={loadProblem(models.error)}
    />
  )
}

type DispatchProps = {
  /** The chosen model with its Agent, or null for Default. */
  value: DispatchModel | null
  onChange: (choice: DispatchModel | null) => void
  disabled?: boolean
  /** The keys of the Agents the Workflow's Agent steps use. */
  agents: string[]
}

/**
 * Which model to Dispatch with: Default, or a model of one of the Agents the Workflow uses, each
 * under its name (with one Agent, just its models). One choice in all, which only that Agent's
 * steps use. It remembers nothing: the caller holds the choice.
 */
export function DispatchModelPicker({ value, onChange, disabled, agents }: DispatchProps) {
  const models = useModels()
  return (
    <ChoicePicker
      label="Model"
      groups={dispatchPickerGroups(models.data, agents, value)}
      value={dispatchOptionValue(value)}
      onChange={(next) => onChange(fromDispatchOptionValue(next))}
      disabled={disabled}
      problem={loadProblem(models.error)}
    />
  )
}
