import { useState, type ReactNode, type RefObject } from 'react'
import { LAYERS } from '../layers'
import { useTouchInput } from '../touch'
import { KeyBar } from './KeyBar'
import { handleDragOver, handleDrop } from './pastes'
import { SelectText } from './SelectText'
import { BACKGROUND, TerminalScreen, type ScreenHandle, type Status } from './TerminalScreen'
import { EMPTY_SCREEN_TEXT, type ScreenText } from './unwrap'
import { UploadNotice } from './UploadNotice'
import { useFileUploads } from './useFileUploads'
import { useStickyCtrl } from './useStickyCtrl'

/**
 * A Task's Terminal screen, filling the space left, and over it, while it is not showing the
 * Session live, why not, with `children` for what can be done about it. Files pasted, dropped or
 * picked go to the Session, and how that goes shows over it too. With touch input, the key bar is under it,
 * its keys disabled while the screen is read-only or not live, and its **Select text** shows what
 * is on the screen as ordinary text. A new `screenKey` gets a screen of its own. `ref` is given
 * the screen's handle. The other props are the screen's.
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
  const uploads = useFileUploads(ref, screen.taskId, screen.readOnly)
  // What was on the screen as Select text was tapped, while that is shown.
  const [selectable, setSelectable] = useState<ScreenText | null>(null)

  function send(files: File[]) {
    ctrl.disarm()
    uploads.send(files)
  }

  return (
    // Around everything, so that a drop on what lies over the screen, Select text included, is
    // taken too. It has no box of its own.
    <div
      style={{ display: 'contents' }}
      onDragEnter={handleDragOver}
      onDragOver={handleDragOver}
      onDrop={(event) => handleDrop(event, send)}
    >
      {/* The terminal area, whose colours are the Terminal's own rather than the theme's. */}
      <div
        style={{
          position: 'relative',
          flex: 1,
          minHeight: 0,
          padding: 4,
          background: BACKGROUND,
        }}
      >
        <TerminalScreen
          key={screenKey}
          ref={ref}
          rewriteInput={ctrl.applyTo}
          onPasteFiles={send}
          {...screen}
        />
        {status && <Notice status={status}>{children}</Notice>}
        <UploadNotice
          uploading={uploads.uploading}
          failures={uploads.failures}
          onDismiss={uploads.dismiss}
        />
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
          onFiles={send}
          onSelectText={() => {
            ctrl.disarm()
            setSelectable(ref.current?.readText() ?? EMPTY_SCREEN_TEXT)
          }}
        />
      )}
      {selectable !== null && <SelectText {...selectable} onClose={() => setSelectable(null)} />}
    </div>
  )
}

/** Why the Terminal is not showing the Session live, with what can be done about it. */
function Notice({ status, children }: { status: Status; children?: ReactNode }) {
  return (
    <div
      className="popover"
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
