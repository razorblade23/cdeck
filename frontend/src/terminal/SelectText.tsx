import { useState } from 'react'
import { LAYERS } from '../layers'
import { BACKGROUND, FONT_FAMILY, FONT_SIZE } from './TerminalScreen'

type Outcome = { copied: true } | { copied: false; why: string }

/**
 * A Terminal screen's text as ordinary text, filling the window, to select with a long press or to
 * take whole with **Copy all**. It shows `text`, and nothing of what the screen does meanwhile. It
 * takes the focus, which puts the on-screen keyboard away, and gives it to nothing as it closes.
 */
export function SelectText({ text, onClose }: { text: string; onClose: () => void }) {
  const [outcome, setOutcome] = useState<Outcome | null>(null) // of the last Copy all

  async function copyAll() {
    // Browsers have no clipboard API over plain HTTP to another machine.
    if (!navigator.clipboard?.writeText) {
      const why = 'Can’t copy: the browser gives this page no clipboard. Use HTTPS or localhost.'
      setOutcome({ copied: false, why })
      return
    }
    try {
      await navigator.clipboard.writeText(text)
    } catch (error) {
      const detail = error instanceof Error ? ` (${error.message})` : ''
      const why = `Can’t copy: the browser refused to take the text${detail}`
      setOutcome({ copied: false, why })
      return
    }
    setOutcome({ copied: true })
  }

  return (
    <div
      role="dialog"
      aria-label="Select text"
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: LAYERS.selectText,
        display: 'flex',
        flexDirection: 'column',
        background: BACKGROUND,
      }}
    >
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: '0.75rem',
          padding: '0.5rem 0.75rem',
          borderBottom: '1px solid #8884',
        }}
      >
        <button type="button" style={{ minHeight: '2.5rem' }} onClick={() => void copyAll()}>
          Copy all
        </button>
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
        <p role="alert" style={{ margin: 0, padding: '0.5rem 0.75rem', overflowWrap: 'anywhere' }}>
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
        }}
      >
        {text}
      </pre>
    </div>
  )
}
