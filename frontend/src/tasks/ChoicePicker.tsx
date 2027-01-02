import { useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { Icon } from '../icons'
import { choiceAfterKey } from './choiceKeys'
import type { PickerGroup } from './modelChoices'

/** Closes the list that is open, if one is: opening another closes it, as they unfold in place. */
let closeOpenList: (() => void) | null = null

/**
 * One choice of a list, as of an Agent or a model: a field that says its label and the current
 * choice, such as "Model: Default (Opus)", and unfolds the list right under it. The focus goes to
 * the current choice as the list opens and back to the field once it closes, on a choice, Escape or
 * Tab. Escape closes the list alone, not what the picker is in. It stays open on a press elsewhere,
 * as closing would move what was pressed from under the pointer.
 */
export function ChoicePicker({
  label,
  groups,
  value,
  onChange,
  disabled,
  problem,
}: {
  label: string
  groups: PickerGroup[]
  value: string
  onChange: (value: string) => void
  disabled?: boolean
  /** What is wrong with the list, in words under the field. */
  problem?: string | null
}) {
  const [asked, setOpen] = useState(false)
  const open = asked && !disabled
  const field = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const id = useId()
  const options = groups.flatMap((group) => group.options)
  const current = options.find((option) => option.value === value)

  useLayoutEffect(() => {
    if (!open) return
    const shut = () => setOpen(false)
    closeOpenList?.()
    closeOpenList = shut
    const box = list.current
    const chosen = box?.querySelector<HTMLElement>('[aria-selected="true"]')
    ;(chosen ?? box?.querySelector<HTMLElement>('[role="option"]'))?.focus()
    return () => {
      if (closeOpenList === shut) closeOpenList = null
    }
  }, [open])

  function close() {
    field.current?.focus()
    setOpen(false)
  }
  function choose(next: string) {
    close()
    if (next !== value) onChange(next)
  }

  function onListKey(event: KeyboardEvent) {
    if (event.ctrlKey || event.metaKey || event.altKey) return
    // From the field, so that Tab goes to what is before or after it.
    if (event.key === 'Tab') return close()
    const shown = [...(list.current?.querySelectorAll<HTMLElement>('[role="option"]') ?? [])]
    const at = shown.indexOf(document.activeElement as HTMLElement)
    const to = choiceAfterKey(event.key, at, options.map((option) => option.label))
    if (to !== null) shown[to]?.focus()
    else if (event.key === 'Escape') close()
    else if ((event.key === 'Enter' || event.key === ' ') && at >= 0) choose(options[at].value)
    else return
    // Neither the page's shortcuts nor what the picker is in get a key meant for the list.
    event.preventDefault()
    event.stopPropagation()
  }

  return (
    <div className="choice-picker">
      <button
        ref={field}
        type="button"
        className="choice-field"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        disabled={disabled}
        onClick={() => setOpen(!open)}
        onKeyDown={(event) => {
          if (event.key === 'Escape' && open) {
            event.stopPropagation()
            close()
          } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault()
            setOpen(true)
          }
        }}
      >
        <span className="choice-current">
          <span className="choice-label">{label}:</span> {current?.label ?? value}
        </span>
        <Icon name="chevronDown" className="fold-chevron" />
      </button>
      {problem && (
        <small role="alert" className="choice-problem">
          {problem}
        </small>
      )}
      {open && (
        <div
          ref={list}
          id={id}
          role="listbox"
          aria-label={label}
          className="choice-list"
          onKeyDown={onListKey}
        >
          {groups.map((group) => {
            const rows = group.options.map((option) => (
              <div
                key={option.value}
                role="option"
                tabIndex={-1}
                aria-selected={option.value === value}
                className="choice-option"
                onClick={() => choose(option.value)}
              >
                <span>{option.label}</span>
                {option.value === value && <Icon name="check" />}
              </div>
            ))
            if (group.heading === null) return rows
            return (
              <div key={group.key} role="group" aria-label={group.heading}>
                <div className="choice-heading" aria-hidden="true">
                  {group.heading}
                </div>
                {rows}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
