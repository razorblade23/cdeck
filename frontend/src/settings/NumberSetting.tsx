import { type UseMutationResult } from '@tanstack/react-query'
import { useId, type ReactNode } from 'react'
import { Mark } from './MarkArea'
import { useNumberField } from './useNumberField'

/**
 * A setting that is one whole number, saved as you leave the field or press Enter. What the server
 * refuses stays in the field, with its reason under it.
 */
export function NumberSetting(props: {
  /** Tells it from the page's other controls, for its "Saved". */
  id: string
  label: string
  min: number
  max: number
  saved: number
  set: UseMutationResult<void, Error, number>
  disabled?: boolean
  hint: ReactNode
}) {
  const hintId = useId()
  const markId = useId()
  const field = useNumberField({
    control: { id: props.id, name: props.label },
    saved: props.saved,
    set: props.set,
  })

  return (
    <form {...field.form}>
      <label className="field">
        <span className="field-label">
          {props.label}
          <Mark id={markId} {...field.mark} />
        </span>
        <input
          {...field.input}
          className="short-number-field"
          min={props.min}
          max={props.max}
          disabled={props.disabled}
          aria-describedby={field.mark.unsaved ? `${markId} ${hintId}` : hintId}
          aria-invalid={field.error ? true : undefined}
        />
      </label>
      {field.error && <p role="alert">Could not save: {field.error}</p>}
      <p id={hintId} className="field-hint">
        {props.hint}
      </p>
    </form>
  )
}
