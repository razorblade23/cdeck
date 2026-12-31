import { type RefObject, useEffect, useId, useRef, useState } from 'react'
import { useDialogProps } from '../dialogProps'
import { keepFocusIn } from '../keepFocusIn'
import { LAYERS } from '../layers'
import { STAY, useBackToClose } from '../navigation'
import { ProblemText } from '../workflows/ProblemText'
import type { SaveQuestion } from '../workflows/saveRefusal'
import { WideningList } from './Refusals'

/**
 * What a save that was refused asks before it is made all the same. Its answers stay at its foot
 * while a long text scrolls above them. The focus starts on **Cancel**, so that a stray Enter
 * agrees to nothing, and while an answer is carried out it can't be closed. Give it a `key` of the
 * question, so that another one in its place is read out and asked afresh.
 */
export function SaveQuestionDialog({
  question,
  busy,
  onAgree,
  onReload,
  onCancel,
}: {
  question: SaveQuestion
  /** The answer being carried out. */
  busy: 'saving' | 'reloading' | null
  onAgree: () => void
  onReload: () => void
  onCancel: () => void
}) {
  const { className = '', style } = useDialogProps()
  const headingId = useId()
  const reasonId = useId()
  const dialog = useRef<HTMLDialogElement>(null)
  const cancel = useRef<HTMLButtonElement>(null)
  const text = useRef<HTMLDivElement>(null)
  const scrolls = useScrolls(text)
  useBackToClose(() => {
    if (busy) return STAY
    onCancel()
  })
  // A disabled button can't keep the focus, which would then leave the dialog.
  useEffect(() => {
    if (busy) dialog.current?.focus()
    else cancel.current?.focus()
  }, [busy])

  return (
    <dialog
      ref={dialog}
      open
      tabIndex={-1}
      aria-labelledby={headingId}
      aria-describedby={reasonId}
      className={`save-question ${className}`}
      style={{ ...style, zIndex: LAYERS.fileDialog }}
      onKeyDown={(e) => {
        // Kept from the panel and the page behind it, which Escape closes too.
        e.stopPropagation()
        if (e.key === 'Escape' && !busy) onCancel()
        if (e.key === 'Tab') keepFocusIn(e, e.currentTarget)
      }}
    >
      <div
        ref={text}
        className="save-question-text"
        // To be scrolled with the keyboard.
        tabIndex={scrolls ? 0 : undefined}
        role={scrolls ? 'group' : undefined}
        aria-labelledby={scrolls ? headingId : undefined}
      >
        <h2 id={headingId} className="run-heading">
          {question.heading}
        </h2>
        <div id={reasonId} className={question.isError ? 'workflow-problem' : undefined}>
          <ProblemText message={question.reason} />
        </div>
        {question.changes.length > 0 && <WideningList changes={question.changes} />}
      </div>
      <div className="run-row save-question-answers" data-scrolls={scrolls || undefined}>
        <button type="button" data-variant="danger" disabled={busy !== null} onClick={onAgree}>
          {busy === 'saving' ? 'Saving…' : question.agree}
        </button>
        {question.offersReload && (
          <button type="button" disabled={busy !== null} onClick={onReload}>
            {busy === 'reloading' ? 'Reloading…' : 'Reload'}
          </button>
        )}
        <button ref={cancel} type="button" disabled={busy !== null} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </dialog>
  )
}

/** Whether the element holds more than it shows, as the window and its content change. */
function useScrolls(ref: RefObject<HTMLElement | null>): boolean {
  const [scrolls, setScrolls] = useState(false)
  useEffect(() => {
    const element = ref.current
    if (!element) return
    const observer = new ResizeObserver(() =>
      setScrolls(element.scrollHeight > element.clientHeight),
    )
    observer.observe(element)
    return () => observer.disconnect()
  }, [ref])
  return scrolls
}
