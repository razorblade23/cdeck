import { useRef, type CSSProperties } from 'react'
import { Icon } from '../icons'
import { Callout } from '../page'
import { CARD_BACKGROUND, PRESETS, contrast, isLegible, lighterShade, stateLike } from './colour'

/** The ink of the check on a swatch: the one that shows better on its fill. */
const inkOn = (fill: string) =>
  contrast(fill, CARD_BACKGROUND) >= contrast(fill, '#ffffff') ? 'dark' : 'light'

/**
 * A Project's colour: six presets and a custom one, a live sample of a Card in it, and a warning
 * where the colour is hard to read on a Card or close to a state's. It warns and never blocks.
 */
export function ColourField(props: {
  value: string
  /** What the Project's name is as typed, for the sample. */
  name: string
  onChange: (colour: string) => void
}) {
  const { value, onChange } = props
  const custom = !PRESETS.some((p) => p.value === value)
  const like = stateLike(value)
  const customInput = useRef<HTMLInputElement>(null)
  return (
    <fieldset className="colour-field">
      <legend className="field-label">Colour</legend>
      <div className="colour-swatches">
        {PRESETS.map((preset) => (
          <label
            key={preset.value}
            className="colour-swatch"
            title={preset.name}
            data-selected={preset.value === value || undefined}
            data-ink={inkOn(preset.value)}
            style={{ '--swatch': preset.value } as CSSProperties}
          >
            <input
              type="radio"
              name="project-colour"
              aria-label={preset.name}
              checked={preset.value === value}
              onChange={() => onChange(preset.value)}
            />
            <Icon name="check" />
          </label>
        ))}
        <label
          className="colour-swatch"
          title="Custom"
          data-custom
          data-selected={custom || undefined}
          data-ink={inkOn(value)}
          style={custom ? ({ '--swatch': value } as CSSProperties) : undefined}
        >
          <input
            ref={customInput}
            type="color"
            aria-label="Custom colour"
            value={value}
            onChange={(e) => onChange(e.target.value)}
          />
          <Icon name={custom ? 'check' : 'plus'} />
        </label>
      </div>
      <div className="colour-sample" aria-hidden="true" style={{ '--sample': value } as CSSProperties}>
        <span className="colour-sample-project">{props.name.trim() || 'Project'}</span>
        <span className="colour-sample-title">A Task</span>
      </div>
      {!isLegible(value) && (
        <Callout tone="warning" role="status">
          This colour is hard to read on a Card.
          <button
            type="button"
            onClick={() => {
              onChange(lighterShade(value))
              customInput.current?.focus() // the button goes with the warning
            }}
          >
            Use a lighter shade
          </button>
        </Callout>
      )}
      {like && (
        <Callout tone="warning" role="status">
          Close to the {like.hue} of {like.state}, so the two are easy to mix up.
        </Callout>
      )}
    </fieldset>
  )
}
