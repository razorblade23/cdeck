import { useNarrowScreen } from '../layout'
import { useModels } from './api'
import {
  agentModelGroup,
  dispatchModelGroups,
  dispatchOptionValue,
  fromDispatchOptionValue,
  fromOptionValue,
  NO_MODEL,
  optionValue,
  type DispatchModel,
} from './modelChoices'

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
  const narrow = useNarrowScreen()
  const models = useModels()
  const options = (models.data && agentModelGroup(models.data, agent)?.options) || []

  return (
    <label style={{ display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }}>
      Model:
      <select
        value={optionValue(value)}
        onChange={(e) => onChange(fromOptionValue(e.target.value))}
        disabled={disabled}
        title={models.error ? `Could not load the models: ${models.error.message}` : undefined}
        // In the phone layout, big enough to tap, and text large enough that it isn't zoomed in on.
        style={narrow ? { minHeight: '2.75rem', fontSize: '1rem' } : undefined}
      >
        {/* Before the models are known, Default alone, so that the choice still shows. */}
        {options.length === 0 && <option value={NO_MODEL}>Default</option>}
        {/* A chosen model not (yet) listed stays shown, so that the select doesn't hide it. */}
        {value !== null &&
          !options.some((o) => o.value === value) && (
            <option value={value}>{value}</option>
          )}
        {options.map((option) => (
          <option key={optionValue(option.value)} value={optionValue(option.value)}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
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
  const narrow = useNarrowScreen()
  const models = useModels()
  const groups = models.data ? dispatchModelGroups(models.data, agents) : []
  const current = dispatchOptionValue(value)
  const listed = groups.some((g) => g.options.some((o) => `${g.key}/${o.value}` === current))

  return (
    <label style={{ display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }}>
      Model:
      <select
        value={current}
        onChange={(e) => onChange(fromDispatchOptionValue(e.target.value))}
        disabled={disabled}
        title={models.error ? `Could not load the models: ${models.error.message}` : undefined}
        style={narrow ? { minHeight: '2.75rem', fontSize: '1rem' } : undefined}
      >
        <option value={NO_MODEL}>Default</option>
        {value !== null && !listed && <option value={current}>{value.model}</option>}
        {groups.map((group) => {
          const options = group.options.map((option) => (
            <option key={`${group.key}/${option.value}`} value={`${group.key}/${option.value}`}>
              {option.label}
            </option>
          ))
          return groups.length === 1 ? (
            options
          ) : (
            <optgroup key={group.key} label={group.agent}>
              {options}
            </optgroup>
          )
        })}
      </select>
    </label>
  )
}
