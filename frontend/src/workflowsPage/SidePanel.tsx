import { type ReactNode, useEffect, useRef } from 'react'
import { LAYERS } from '../layers'
import { useBackToClose } from '../navigation'

/**
 * What the editor opens over its page: a panel down the right side, or in the phone layout a sheet
 * up from the bottom. It is not modal, so what is beside it can still be tapped. **Done**, Escape
 * and, on a phone, the back button close it.
 */
export function SidePanel({
  title,
  onClose,
  children,
}: {
  title: string
  onClose: () => void
  children: ReactNode
}) {
  const panel = useRef<HTMLElement>(null)
  useBackToClose(onClose)
  // The panel rather than a field, which would raise a phone's keyboard.
  useEffect(() => panel.current?.focus(), [title])

  return (
    <aside
      ref={panel}
      className="side-panel"
      role="dialog"
      aria-label={title}
      tabIndex={-1}
      style={{ zIndex: LAYERS.editorPanel }}
      onKeyDown={(e) => {
        if (e.key === 'Escape') onClose()
      }}
    >
      <div className="run-bar">
        <strong className="run-title">{title}</strong>
        <button type="button" onClick={onClose}>
          Done
        </button>
      </div>
      <div className="side-panel-body">{children}</div>
    </aside>
  )
}
