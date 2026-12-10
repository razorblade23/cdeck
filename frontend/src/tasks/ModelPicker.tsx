import { useNarrowScreen } from '../layout'
import { useModels } from './api'
import { fromOptionValue, modelGroups, NO_MODEL, optionValue } from './modelChoices'

type Props = {
  /** The chosen model's id, or null for the default. */
  value: string | null
  onChange: (model: string | null) => void
  disabled?: boolean
}

/**
 * Which model to run with, chosen from those of each Agent, Default first. It shows the current
 * choice, such as "Model: Default (Opus)", and remembers nothing: the caller holds the choice.
 */
export function ModelPicker({ value, onChange, disabled }: Props) {
  const narrow = useNarrowScreen()
  const models = useModels()
  const groups = models.data ? modelGroups(models.data) : []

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
        {groups.length === 0 && <option value={NO_MODEL}>Default</option>}
        {/* A chosen model not (yet) listed stays shown, so that the select doesn't hide it. */}
        {value !== null &&
          !groups.some((g) => g.options.some((o) => o.value === value)) && (
            <option value={value}>{value}</option>
          )}
        {groups.map((group) => (
          <optgroup key={group.agent} label={group.agent}>
            {group.options.map((option) => (
              <option key={optionValue(option.value)} value={optionValue(option.value)}>
                {option.label}
              </option>
            ))}
          </optgroup>
        ))}
      </select>
    </label>
  )
}
