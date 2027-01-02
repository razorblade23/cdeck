/** The parts only the phone layout of a Run's page has: its compact top, and its two tabs. */
import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from 'react'
import { Icon } from '../icons'
import { IconButton } from '../IconButton'
import { usePanes } from '../layout'
import type { RunPage } from './runPage'
import { PHONE_TABS, phonePanelId, phoneTabId, type PhoneTab } from './phoneTabs'
import { TrackPicksButton } from './TrackPicksButton'

/**
 * The top of the page: the Task's title and **Close**, then a line of the Workflow and the state with
 * **Details**, which opens the rest in place: the whole Workflow, the Track and why, and
 * **Cancel Run**.
 */
export function PhoneRunBar({
  header,
  projectId,
  cancel,
  onClose,
}: {
  header: RunPage['header']
  projectId: number
  cancel: { isPending: boolean; error: Error | null; mutate: () => void }
  onClose: () => void
}) {
  const [open, setOpen] = useState(false)
  const detailsId = useId()
  const { track } = header
  return (
    <header className="run-phone-bar">
      <div className="run-phone-top">
        <PhoneTitle title={header.taskTitle} />
        <IconButton icon="close" label="Close" onClick={onClose} />
      </div>
      <div className="run-phone-line">
        <small className="run-page-meta">
          <span className="run-phone-workflow">{header.workflow}</span>
          <span aria-hidden="true">·</span>
          <span className="run-state" data-state={header.state}>
            {header.stateLabel}
          </span>
        </small>
        <button
          type="button"
          className="run-phone-toggle"
          aria-expanded={open}
          aria-controls={detailsId}
          onClick={() => setOpen(!open)}
        >
          Details
          <Icon name="chevronDown" className="fold-chevron" />
        </button>
      </div>
      <div id={detailsId} className="run-phone-details" hidden={!open}>
        {/* Whole here, as the line above may cut it. */}
        <p>Workflow: {header.workflow}</p>
        <div className="run-phone-track">
          <span>
            Track: {track.track}
            {track.rule && ` · ${track.rule}`}
          </span>
          <TrackPicksButton projectId={projectId} />
        </div>
        {track.assessment && <p>{track.assessment}</p>}
        {track.why && <p>{track.why}</p>}
        {header.cancellable && (
          <button
            type="button"
            disabled={cancel.isPending}
            onClick={() => {
              if (window.confirm(header.cancelQuestion)) cancel.mutate()
            }}
          >
            Cancel Run
          </button>
        )}
        {cancel.error && <Refusal>{cancel.error.message}</Refusal>}
      </div>
    </header>
  )
}

/**
 * Why what you pressed was not done, said by the button. In the phone layout that may be past the
 * edge of what scrolls, so it is brought into view as it appears, without moving the focus.
 */
export function Refusal({ children }: { children: ReactNode }) {
  const text = useRef<HTMLParagraphElement>(null)
  const phone = usePanes() === 1
  useEffect(() => {
    if (phone) text.current?.scrollIntoView({ block: 'nearest' })
  }, [phone, children])
  return (
    <p ref={text} className="run-refusal" role="alert">
      {children}
    </p>
  )
}

/** The Task's title on two lines. One that is cut there is a button that shows all of it. */
function PhoneTitle({ title }: { title: string }) {
  const text = useRef<HTMLSpanElement>(null)
  const [cut, setCut] = useState(false)
  const [whole, setWhole] = useState(false)
  // Measured, as how much fits depends on the script, the font and the width of the phone.
  useLayoutEffect(() => {
    const element = text.current
    if (!element || whole) return
    const measure = () => setCut(element.scrollHeight > element.clientHeight + 1)
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    return () => observer.disconnect()
  }, [title, whole, cut])
  const words = (
    <span ref={text} className="run-phone-title-text" data-whole={whole || undefined}>
      {title}
    </span>
  )
  return (
    // Takes the focus once a Gate you answered is gone.
    <strong className="run-page-title" tabIndex={-1}>
      {cut ? (
        <button type="button" aria-expanded={whole} onClick={() => setWhole(!whole)}>
          {words}
        </button>
      ) : (
        words
      )}
    </strong>
  )
}

/** The top of the page before its Run is read: what it waits for, and a way out. */
export function PhoneWaitingBar({ children, onClose }: { children: ReactNode; onClose: () => void }) {
  return (
    <header className="run-phone-bar">
      <div className="run-phone-top">
        <p>{children}</p>
        <IconButton icon="close" label="Close" onClick={onClose} />
      </div>
    </header>
  )
}

/** The two tabs of a Run that needs you: what waits, by its name, and **Run**. */
export function PhoneTabs({
  id,
  waiting,
  selected,
  onSelect,
}: {
  id: string
  waiting: string
  selected: PhoneTab
  onSelect: (tab: PhoneTab) => void
}) {
  const list = useRef<HTMLDivElement>(null)
  function onKeyDown(event: KeyboardEvent) {
    const at = PHONE_TABS.indexOf(selected)
    const to = {
      ArrowRight: (at + 1) % PHONE_TABS.length,
      ArrowLeft: (at + PHONE_TABS.length - 1) % PHONE_TABS.length,
      Home: 0,
      End: PHONE_TABS.length - 1,
    }[event.key]
    if (to === undefined) return
    event.preventDefault()
    onSelect(PHONE_TABS[to])
    list.current?.querySelectorAll<HTMLElement>('[role="tab"]')[to].focus()
  }
  return (
    <div
      ref={list}
      className="run-phone-tabs"
      role="tablist"
      aria-label="Run"
      onKeyDown={onKeyDown}
    >
      {PHONE_TABS.map((tab) => (
        <button
          key={tab}
          type="button"
          role="tab"
          id={phoneTabId(id, tab)}
          className="column-tab"
          aria-selected={selected === tab}
          aria-controls={phonePanelId(id, tab)}
          tabIndex={selected === tab ? undefined : -1}
          onClick={() => onSelect(tab)}
        >
          {tab === 'waiting' ? waiting : 'Run'}
        </button>
      ))}
    </div>
  )
}
