import { useState } from 'react'
import { LAYERS } from '../layers'
import { clipboardRefused, noClipboard } from './clipboard'
import { BACKGROUND, FONT_FAMILY, FONT_SIZE } from './TerminalScreen'
import { drawnText, unwrap } from './unwrap'

type Outcome = { copied: true } | { copied: false; why: string }

/**
 * A Terminal screen's text as ordinary text, filling the window, to select with a long press or to
 * take whole with **Copy all**. It shows `lines`, and nothing of what the screen does meanwhile. A
 * long line the Agent broke itself is joined up again, unless **Keep line breaks** is on. It
 * takes the focus, which puts the on-screen keyboard away, and gives it to nothing as it closes.
 */
export function SelectText({
  lines,
  columns,
  onClose,
}: {
  lines: string[]
  columns: number
  onClose: () => void
}) {
  const [keepBreaks, setKeepBreaks] = useState(false)
  const text = keepBreaks ? drawnText(lines) : unwrap(lines, columns)
  const [outcome, setOutcome] = useState<Outcome | null>(null) // of the last Copy all

  async function copyAll() {
    if (!navigator.clipboard?.writeText) {
      setOutcome({ copied: false, why: noClipboard('copy') })
      return
    }
    try {
      await navigator.clipboard.writeText(text)
    } catch (error) {
      setOutcome({
        copied: false,
        why: clipboardRefused('copy', 'to take the text', error),
      })
      return
    }
    setOutcome({ copied: true })
  }

  return (
    <div
      role="dialog"
      aria-label="Select text"
      className="full-view"
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: LAYERS.selectText,
        display: 'flex',
        flexDirection: 'column',
      }}
    >
      <div
        className="view-bar"
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: '0.75rem',
          padding: '0.5rem 0.75rem',
        }}
      >
        <button
          type="button"
          data-variant="primary"
          style={{ minHeight: '2.5rem' }}
          onClick={() => void copyAll()}
        >
          Copy all
        </button>
        <label style={{ display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
          <input
            type="checkbox"
            checked={keepBreaks}
            onChange={(event) => {
              setKeepBreaks(event.target.checked)
              setOutcome(null)
            }}
          />
          Keep line breaks
        </label>
        {outcome?.copied && <span role="status">Copied</span>}
        <button
          type="button"
          autoFocus
          style={{ minHeight: '2.5rem', marginLeft: 'auto' }}
          onClick={onClose}
        >
          Close
        </button>
      </div>
      {outcome?.copied === false && (
        <p
          role="alert"
          style={{
            margin: 0,
            padding: '0.5rem 0.75rem',
            overflowWrap: 'anywhere',
          }}
        >
          {outcome.why}
        </p>
      )}
      <pre
        style={{
          flex: 1,
          minHeight: 0,
          overflow: 'auto',
          overscrollBehavior: 'contain',
          margin: 0,
          padding: '0.5rem',
          fontFamily: FONT_FAMILY,
          fontSize: FONT_SIZE,
          lineHeight: 1.25,
          userSelect: 'text',
          // On the terminal area's background, as the text was.
          background: BACKGROUND,
          color: '#eeeeee',
        }}
      >
        {text}
      </pre>
    </div>
  )
}
