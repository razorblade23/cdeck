import type { UseMutationResult } from '@tanstack/react-query'
import { useState, type ChangeEvent } from 'react'
import { isTypedUnsaved, onLeave, typedNumber } from './numberField'
import { useSavedMark } from './useSavedMark'
import type { Control } from './savedMark'

/**
 * What the number fields of Settings share: the number is saved as you leave the field or press
 * Enter, and one that is refused stays in it, with its reason.
 */
export function useNumberField({
  control,
  saved,
  set,
  refusal,
}: {
  control: Control
  saved: number
  set: UseMutationResult<unknown, Error, number>
  /** Why a number can't be sent at all, or null. Without it the server judges every one. */
  refusal?: (value: number) => string | null
}) {
  const mark = useSavedMark(control)
  // What is typed and not yet saved, a refused value too.
  const [typed, setTyped] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)

  function save() {
    const next = onLeave(typed, saved, set.isPending ? set.variables : null)
    if (typed === null || next === 'nothing') return
    const value = typedNumber(typed)
    const refused = next === 'send' ? (refusal?.(value) ?? null) : null
    setProblem(refused)
    if (refused !== null || next === 'forget') {
      if (next === 'forget') setTyped(null)
      set.reset()
      return
    }
    const done = mark.begin()
    set.mutate(value, {
      onSuccess: () => {
        // What you typed while it was saving is still to be sent.
        setTyped((now) => (now === typed ? null : now))
        done()
      },
    })
  }

  // What is on its way is no longer yours to save.
  const onItsWay =
    typed !== null && set.isPending && Object.is(typedNumber(typed), set.variables)
  return {
    error: problem ?? set.error?.message,
    /** For the field's `Mark`. */
    mark: { saved: mark.saved, unsaved: isTypedUnsaved(typed, saved) && !onItsWay },
    input: {
      type: 'number',
      inputMode: 'numeric',
      value: typed ?? String(saved),
      onChange: (e: ChangeEvent<HTMLInputElement>) => {
        setTyped(e.target.value)
        mark.clear()
      },
      onBlur: save,
    } as const,
    form: {
      noValidate: true,
      onSubmit: (e: { preventDefault: () => void }) => {
        e.preventDefault()
        save()
      },
    },
  }
}
