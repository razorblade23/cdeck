import { useEffect, useState, type FormEvent, type KeyboardEvent } from 'react'
import { LAYERS } from '../layers'
import { useNarrowScreen } from '../layout'
import { useBackToClose } from '../navigation'
import type { Project } from '../projects/api'
import { useTouchInput } from '../touch'
import { useCaptureIdea } from './api'

type Props = {
  projects: Project[]
  defaultProjectId: number | null
  onClose: () => void
}

/** Quick capture: free text (several lines allowed) and an optional Project. */
export function QuickCapture({ projects, defaultProjectId, onClose }: Props) {
  const capture = useCaptureIdea()
  const touch = useTouchInput()
  const [text, setText] = useState('')
  const [projectId, setProjectId] = useState<number | null>(defaultProjectId)
  const narrow = useNarrowScreen()
  useBackToClose(onClose)

  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  function submit(event: FormEvent) {
    event.preventDefault()
    if (text.trim() === '') return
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
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: LAYERS.quickCapture,
        background: '#0006',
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
          background: 'Canvas',
          padding: '1rem',
          borderRadius: 6,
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
          rows={4}
          autoFocus
        />
        <label>
          Project{' '}
          <select
            value={projectId ?? ''}
            onChange={(e) => setProjectId(e.target.value === '' ? null : Number(e.target.value))}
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
          <p role="alert" style={{ color: 'crimson', margin: 0 }}>
            {capture.error.message}
          </p>
        )}
        <div style={{ display: 'flex', gap: 6 }}>
          <button type="submit" disabled={capture.isPending}>
            Capture
          </button>
          <button type="button" onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </div>
  )
}
