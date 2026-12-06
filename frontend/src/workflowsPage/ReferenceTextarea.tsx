/**
 * A textarea of the editor's panel that, where a `{{` is being typed in a prompt, message or
 * comment, offers below it the references the Step may make. They are a plain row of buttons
 * rather than a popup at the caret, which a phone's keyboard and narrow screen leave no room for.
 */
import { type ComponentProps, useEffect, useLayoutEffect, useRef, useState } from 'react'
import {
  caretAfterSelecting,
  caretAfterTyping,
  closesOffers,
  insertReference,
  offersAt,
} from '../workflows/references'
import type { Path } from '../workflows/stepTree'

type Props = Omit<ComponentProps<'textarea'>, 'value' | 'onChange'> & {
  /** The file's text. */
  text: string
  /** Where in the file what is written here stands. */
  path: Path
  value: string
  onChange: (e: { target: { value: string } }) => void
}

export function ReferenceTextarea({ text, path, value, onChange, ...props }: Props) {
  const area = useRef<HTMLTextAreaElement>(null)
  const offers = useRef<HTMLDivElement>(null)
  /** Where the caret stands, or null while nothing is to be offered. */
  const [caret, setCaret] = useState<number | null>(null)
  /** Where the caret belongs once a chosen reference is written. */
  const [moveTo, setMoveTo] = useState<{ caret: number } | null>(null)

  const offered = offersAt(text, path, value, caret)
  const open = offered.length > 0

  useLayoutEffect(() => {
    if (!moveTo) return
    area.current?.focus()
    area.current?.setSelectionRange(moveTo.caret, moveTo.caret)
  }, [moveTo])
  // In a phone's sheet, with its keyboard up, they may begin below what is in view.
  useEffect(() => {
    if (open) offers.current?.scrollIntoView({ block: 'nearest' })
  }, [open])

  function choose(reference: string) {
    const made = insertReference(value, caret as number, reference)
    setCaret(null)
    setMoveTo({ caret: made.caret })
    onChange({ target: { value: made.value } })
  }

  return (
    <div
      className="run-stack"
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setCaret(null)
      }}
      onKeyDown={(e) => {
        if (!closesOffers(e.key, open)) return
        e.stopPropagation() // Escape closes these first, and only then the panel
        setCaret(null)
        area.current?.focus()
      }}
    >
      <textarea
        {...props}
        ref={area}
        value={value}
        onChange={(e) => {
          setCaret(caretAfterTyping(e.target.readOnly, e.target.selectionStart))
          onChange(e)
        }}
        onSelect={(e) => {
          const { selectionStart, selectionEnd } = e.currentTarget
          setCaret((was) => caretAfterSelecting(was, selectionStart, selectionEnd))
        }}
      />
      {open && (
        <div ref={offers} className="reference-offers" role="group" aria-label="Values to insert">
          {offered.map((reference) => (
            <button
              key={reference}
              type="button"
              // The textarea keeps the focus, and a phone its keyboard.
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => choose(reference)}
            >
              {reference}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
