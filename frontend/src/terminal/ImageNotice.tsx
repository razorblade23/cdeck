import type { SyntheticEvent } from 'react'
import { LAYERS } from '../layers'

// Keeps the focus where it is, and so the on-screen keyboard open or closed, as it was.
const keepFocus = (event: SyntheticEvent) => event.preventDefault()

/**
 * How pasting images goes, along the bottom of the Terminal it lies over: that one is being
 * uploaded, and why any didn't arrive. Nothing if there is neither.
 */
export function ImageNotice({
  uploading,
  failures,
  onDismiss,
}: {
  uploading: boolean
  failures: string[]
  onDismiss: () => void
}) {
  if (!uploading && failures.length === 0) return null
  return (
    <div
      onPointerDown={keepFocus}
      onMouseDown={keepFocus}
      style={{
        position: 'absolute',
        bottom: 0,
        left: 0,
        right: 0,
        zIndex: LAYERS.terminalNotice,
        maxHeight: '60%',
        overflow: 'auto',
        overflowWrap: 'anywhere',
        background: '#222222',
        borderTop: '1px solid #8886',
        padding: '0.5rem 0.75rem',
      }}
    >
      {uploading && (
        <p role="status" style={{ margin: 0 }}>
          Uploading image…
        </p>
      )}
      {failures.length > 0 && (
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
          <div role="alert" style={{ flex: 1, minWidth: 0 }}>
            {failures.map((failure, index) => (
              <p key={index} style={{ margin: 0 }}>
                {failure}
              </p>
            ))}
          </div>
          <button
            type="button"
            style={{ flexShrink: 0, minWidth: '2.75rem', minHeight: '2.5rem' }}
            onClick={onDismiss}
          >
            OK
          </button>
        </div>
      )}
    </div>
  )
}
