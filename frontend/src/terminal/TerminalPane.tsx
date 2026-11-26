import type { ReactNode, Ref } from 'react'
import { LAYERS } from '../layers'
import { TerminalScreen, type ScreenHandle, type Status } from './TerminalScreen'

/**
 * A Task's Terminal screen, filling the space left, and over it, while it is not showing the
 * Session live, why not, with `children` for what can be done about it. A new `screenKey` gets a
 * screen of its own. The other props are the screen's.
 */
export function TerminalPane({
  screenKey,
  status,
  children,
  ...screen
}: {
  screenKey?: number
  ref?: Ref<ScreenHandle>
  taskId: number
  readOnly: boolean
  status: Status | null
  onStatus: (status: Status | null) => void
  shouldFocus?: () => boolean
  children?: ReactNode
}) {
  return (
    <div style={{ position: 'relative', flex: 1, minHeight: 0, padding: 4 }}>
      <TerminalScreen key={screenKey} {...screen} />
      {status && <Notice status={status}>{children}</Notice>}
    </div>
  )
}

/** Why the Terminal is not showing the Session live, with what can be done about it. */
function Notice({ status, children }: { status: Status; children?: ReactNode }) {
  return (
    <div
      style={{
        position: 'absolute',
        top: '1rem',
        left: '50%',
        transform: 'translateX(-50%)',
        zIndex: LAYERS.terminalNotice,
        width: 'max-content',
        maxWidth: '90%',
        maxHeight: '80%',
        overflow: 'auto',
        overflowWrap: 'anywhere',
        textAlign: 'center',
        background: '#222222',
        border: '1px solid #8886',
        borderRadius: 6,
        padding: '0.75rem 1.5rem',
      }}
    >
      <div role="status" style={{ marginBottom: '0.5rem' }}>
        {describe(status).map((line) => (
          <p key={line} style={{ margin: 0 }}>
            {line}
          </p>
        ))}
      </div>
      {children}
    </div>
  )
}

function describe(status: Status): string[] {
  switch (status.kind) {
    case 'ended':
      return ['Session ended.']
    case 'no_session':
      return ['This Task has no live Session.']
    case 'task_not_found':
      return ['This Task does not exist.']
    case 'reconnecting':
      return status.why === undefined ? ['Reconnecting…'] : [status.why, 'Reconnecting…']
  }
}
