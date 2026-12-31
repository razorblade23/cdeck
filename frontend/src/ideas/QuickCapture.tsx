import { useEffect, useState, type FormEvent, type KeyboardEvent } from 'react'
import { LAYERS } from '../layers'
import { useNarrowScreen } from '../layout'
import { STAY, useBackToClose } from '../navigation'
import type { Project } from '../projects/api'
import { useTouchInput } from '../touch'
import { useCaptureIdea } from './api'
import { captureFailure, captureProject } from './captureProject'

type Props = {
  projects: Project[]
  defaultProjectId: number | null
  onClose: () => void
}

/**
 * Quick capture: free text (several lines allowed) and an optional Project. It can open before the
 * Projects are there: `defaultProjectId` is null until the right one is known.
 */
export function QuickCapture({ projects, defaultProjectId, onClose }: Props) {
  const capture = useCaptureIdea()
  const touch = useTouchInput()
  const [text, setText] = useState('')
  const [settled, setSettled] = useState<number | null | undefined>(undefined)
  const next = captureProject(settled, defaultProjectId, capture.isPending)
  if (next !== settled) setSettled(next)
  const projectId = next ?? null
  const narrow = useNarrowScreen()
  // Nothing closes it while the Idea is saved, as a failure would then have nowhere to show.
  const saving = capture.isPending
  useBackToClose(() => (saving ? STAY : onClose()))

  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === 'Escape' && !saving) onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose, saving])

  function submit(event: FormEvent) {
    event.preventDefault()
    if (text.trim() === '' || capture.isPending) return
    capture.mutate({ text, project_id: projectId }, { onSuccess: onClose })
  }

  // Enter saves, Shift+Enter adds a line. With touch input Enter adds a line too, as an
  // on-screen keyboard has no easy Shift+Enter, so that only the Capture button saves.
  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !touch) {
      event.preventDefault()
      event.currentTarget.form?.requestSubmit()
    }
  }

  return (
    <div
      role="dialog"
      aria-label="Quick capture"
      className="backdrop"
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: LAYERS.quickCapture,
        display: 'grid',
        placeItems: 'start center',
        paddingTop: '10vh',
        // The phone layout leaves the on-screen keyboard room, and scrolls what still doesn't fit.
        ...(narrow && {
          gridTemplateColumns: 'minmax(0, 1fr)',
          alignContent: 'start',
          padding: '0.5rem',
          overflowY: 'auto',
          overscrollBehavior: 'contain',
        }),
      }}
    >
      <form
        onSubmit={submit}
        className={narrow ? 'popover fits-phone' : 'popover'}
        style={{
          padding: '1rem',
          width: narrow ? '100%' : 'min(32rem, 90vw)',
          display: 'grid',
          gap: 8,
        }}
      >
        <textarea
          aria-label="Idea"
          placeholder={
            touch
              ? 'An idea… (Enter for a new line, Capture to save)'
              : 'An idea… (Enter to save, Shift+Enter for a new line)'
          }
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKeyDown}
          readOnly={capture.isPending}
          rows={4}
          autoFocus
        />
        <label>
          Project{' '}
          <select
            value={projectId ?? ''}
            disabled={capture.isPending}
            onChange={(e) => setSettled(e.target.value === '' ? null : Number(e.target.value))}
          >
            <option value="">No project</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        {capture.error && (
          <p role="alert" style={{ margin: 0 }}>
            {captureFailure(capture.error)}
          </p>
        )}
        <div style={{ display: 'flex', gap: 6 }}>
          <button type="submit" data-variant="primary" disabled={capture.isPending}>
            {capture.isPending ? 'Capturing…' : 'Capture'}
          </button>
          <button type="button" onClick={onClose} disabled={saving}>
            Cancel
          </button>
        </div>
      </form>
    </div>
  )
}
