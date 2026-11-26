import { useState, type CSSProperties, type SyntheticEvent } from 'react'
import { LAYERS } from '../layers'
import type { Key } from './keys'

type KeyButton = { key: Key; label: string; name?: string }

const BEFORE_CTRL: KeyButton[] = [
  { key: 'escape', label: 'Esc' },
  { key: 'tab', label: 'Tab' },
  { key: 'shiftTab', label: 'Shift+Tab' },
  { key: 'left', label: '←', name: 'Left arrow' },
  { key: 'up', label: '↑', name: 'Up arrow' },
  { key: 'down', label: '↓', name: 'Down arrow' },
  { key: 'right', label: '→', name: 'Right arrow' },
]

const AFTER_CTRL: KeyButton[] = [
  { key: 'interrupt', label: 'Ctrl+C' },
  { key: 'newline', label: 'Newline' },
]

const BUTTON: CSSProperties = { flexShrink: 0, minWidth: '2.75rem', minHeight: '2.5rem' }

const ARMED: CSSProperties = {
  background: '#eeeeee',
  color: '#111111',
  border: '1px solid #eeeeee',
  borderRadius: 4,
  fontWeight: 'bold',
}

// Keeps the focus where it is, and so the on-screen keyboard open or closed, as it was. Touch
// events are left alone, so that the row still scrolls.
const keepFocus = (event: SyntheticEvent) => event.preventDefault()

/**
 * The keys a phone's keyboard lacks, in one row under a Terminal, after **Select text**. Tapping
 * one doesn't move the focus. While `disabled`, no key can be tapped, but **Select text** can.
 */
export function KeyBar({
  disabled,
  ctrlArmed,
  onCtrl,
  onKey,
  onPaste,
  onSelectText,
}: {
  disabled: boolean
  ctrlArmed: boolean
  onCtrl: () => void
  onKey: (key: Key) => void
  /** Given the clipboard's text. */
  onPaste: (text: string) => void
  onSelectText: () => void
}) {
  const [problem, setProblem] = useState<string | null>(null) // why the last Paste did nothing

  async function paste() {
    // Browsers have no clipboard API over plain HTTP to another machine.
    if (!navigator.clipboard?.readText) {
      setProblem('Can’t paste: the browser gives this page no clipboard. Use HTTPS or localhost.')
      return
    }
    let text: string
    try {
      text = await navigator.clipboard.readText()
    } catch (error) {
      const why = error instanceof Error ? ` (${error.message})` : ''
      setProblem(`Can’t paste: the browser refused to give the clipboard${why}`)
      return
    }
    onPaste(text)
  }

  /** Any key tapped puts an earlier message away. */
  function tap(act: () => void) {
    setProblem(null)
    act()
  }

  const button = ({ key, label, name }: KeyButton) => (
    <button
      key={key}
      type="button"
      aria-label={name}
      disabled={disabled}
      style={BUTTON}
      onClick={() => tap(() => onKey(key))}
    >
      {label}
    </button>
  )

  return (
    <div
      onPointerDown={keepFocus}
      onMouseDown={keepFocus}
      style={{ position: 'relative', flexShrink: 0, userSelect: 'none' }}
    >
      {/* Over the Terminal, which so keeps its size. */}
      {problem && !disabled && (
        <div
          style={{
            position: 'absolute',
            bottom: '100%',
            left: 0,
            right: 0,
            zIndex: LAYERS.terminalNotice,
            display: 'flex',
            alignItems: 'center',
            gap: '0.75rem',
            padding: '0.5rem 0.75rem',
            background: '#222222',
            borderTop: '1px solid #8886',
          }}
        >
          <span role="alert" style={{ flex: 1, overflowWrap: 'anywhere' }}>
            {problem}
          </span>
          <button type="button" style={BUTTON} onClick={() => setProblem(null)}>
            OK
          </button>
        </div>
      )}
      <div
        role="toolbar"
        aria-label="Terminal keys"
        style={{
          display: 'flex',
          gap: 6,
          overflowX: 'auto',
          overscrollBehaviorX: 'contain',
          padding: '0.35rem 0.5rem',
          borderTop: '1px solid #8884',
        }}
      >
        <button type="button" style={BUTTON} onClick={() => tap(onSelectText)}>
          Select text
        </button>
        {BEFORE_CTRL.map(button)}
        <button
          type="button"
          aria-pressed={ctrlArmed}
          disabled={disabled}
          style={ctrlArmed ? { ...BUTTON, ...ARMED } : BUTTON}
          onClick={() => tap(onCtrl)}
        >
          Ctrl
        </button>
        {AFTER_CTRL.map(button)}
        <button
          type="button"
          disabled={disabled}
          style={BUTTON}
          onClick={() => tap(() => void paste())}
        >
          Paste
        </button>
      </div>
    </div>
  )
}
