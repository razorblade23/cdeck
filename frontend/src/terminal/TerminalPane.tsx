import { useState, type ReactNode, type RefObject } from 'react'
import { LAYERS } from '../layers'
import { useTouchInput } from '../touch'
import { KeyBar } from './KeyBar'
import { SelectText } from './SelectText'
import { TerminalScreen, type ScreenHandle, type Status } from './TerminalScreen'
import { useStickyCtrl } from './useStickyCtrl'

/**
 * A Task's Terminal screen, filling the space left, and over it, while it is not showing the
 * Session live, why not, with `children` for what can be done about it. With touch input, the key
 * bar is under it, its keys disabled while the screen is read-only or not live, and its **Select
 * text** shows what is on the screen as ordinary text. A new `screenKey` gets a screen of its own.
 * `ref` is given the screen's handle. The other props are the screen's.
 */
export function TerminalPane({
  screenKey,
  ref,
  status,
  children,
  ...screen
}: {
  screenKey?: number
  ref: RefObject<ScreenHandle | null>
  taskId: number
  readOnly: boolean
  status: Status | null
  onStatus: (status: Status | null) => void
  shouldFocus?: () => boolean
  children?: ReactNode
}) {
  const touch = useTouchInput()
  const keysDisabled = screen.readOnly || status !== null
  const ctrl = useStickyCtrl(!touch || keysDisabled)
  // What was on the screen as Select text was tapped, while that is shown.
  const [selectable, setSelectable] = useState<string | null>(null)

  return (
    <>
      <div style={{ position: 'relative', flex: 1, minHeight: 0, padding: 4 }}>
        <TerminalScreen key={screenKey} ref={ref} rewriteInput={ctrl.applyTo} {...screen} />
        {status && <Notice status={status}>{children}</Notice>}
      </div>
      {touch && (
        <KeyBar
          disabled={keysDisabled}
          ctrlArmed={ctrl.armed}
          onCtrl={ctrl.toggle}
          onKey={(key) => {
            ctrl.disarm()
            ref.current?.press(key)
          }}
          onPaste={(text) => {
            ctrl.disarm()
            ref.current?.paste(text)
          }}
          onSelectText={() => {
            ctrl.disarm()
            setSelectable(ref.current?.readText() ?? '')
          }}
        />
      )}
      {selectable !== null && <SelectText text={selectable} onClose={() => setSelectable(null)} />}
    </>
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
