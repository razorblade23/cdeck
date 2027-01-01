import { type UseMutationResult } from '@tanstack/react-query'
import { useId, useState, type ReactNode } from 'react'

/**
 * A setting that is one whole number, saved as you leave the field or press Enter. What the server
 * refuses stays in the field, with its reason under it.
 */
export function NumberSetting(props: {
  label: string
  min: number
  max: number
  saved: number
  set: UseMutationResult<void, Error, number>
  disabled?: boolean
  hint: ReactNode
}) {
  const { saved, set } = props
  const hintId = useId()
  // What is typed and not yet saved, a refused value too.
  const [typed, setTyped] = useState<string | null>(null)

  function save() {
    if (typed === null) return
    // Nothing typed is no number, rather than 0, and is refused with the same words.
    const value = typed.trim() === '' ? NaN : Number(typed)
    if (value === saved) {
      setTyped(null)
      set.reset()
    } else set.mutate(value, { onSuccess: () => setTyped(null) })
  }

  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault()
        save()
      }}
    >
      <label className="field">
        <span className="field-label">{props.label}</span>
        <input
          type="number"
          className="short-number-field"
          inputMode="numeric"
          min={props.min}
          max={props.max}
          value={typed ?? String(saved)}
          disabled={props.disabled}
          aria-describedby={hintId}
          aria-invalid={set.error ? true : undefined}
          onChange={(e) => setTyped(e.target.value)}
          onBlur={save}
        />
      </label>
      {set.error && <p role="alert">Could not save: {set.error.message}</p>}
      <p id={hintId} className="field-hint">
        {props.hint}
      </p>
    </form>
  )
}
