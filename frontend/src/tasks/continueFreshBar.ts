import type { components } from '../api/schema.d.ts'
import { PRESS_LABEL, type ContinueFreshView } from './continueFresh.ts'

type LiveSession = components['schemas']['LiveSessionRead']

/** What is read of a live Session to decide what a bar shows of Continue fresh. */
export type BarSession = Pick<LiveSession, 'continue_fresh' | 'usage'>

export type OfferSetting = components['schemas']['ContinueFreshOfferRead']

export type ContinueFreshBar = {
  /** Context use has reached the threshold: the figure is amber. */
  full: boolean
  /** Whether the bar shows Continue fresh at all. */
  shown: boolean
}

const NOTHING: ContinueFreshBar = { full: false, shown: false }

/**
 * What a bar shows for the live Session `session`, undefined for none, with the offer set as
 * `setting`, undefined until it is read. One under way, and one that failed and needs you, show
 * whatever the setting and Context. An Agent that doesn't support it gets neither.
 */
export function continueFreshBar(
  session: BarSession | undefined,
  setting: OfferSetting | undefined,
): ContinueFreshBar {
  if (!session) return NOTHING
  const { refusal, progress } = session.continue_fresh
  if (refusal?.code === 'agent_unsupported') return NOTHING
  const context = session.usage?.context_percentage
  const full = !!setting?.shown && context != null && context >= setting.percentage
  // Any other state is one under way, or one that needs you.
  const state = progress?.state
  const going =
    state !== undefined &&
    state !== 'done' &&
    !(state === 'stopped' && progress?.reason?.code === 'cancelled')
  return { full, shown: full || going }
}

export const CANCEL_LABEL = 'Cancel Continue fresh'
export const CANCELLING_LABEL = 'Cancelling…'

/** Continue fresh's one icon in a bar. */
export type BarIcon = {
  icon: 'note' | 'close'
  /** Its name, and the first line of its tooltip. */
  label: string
  detail: string | null
  disabled: boolean
  /** What a press does: Continue fresh, its Cancel, or nothing. */
  press: 'continue' | 'cancel' | null
}

/**
 * The icon for `view` in a bar, null with a Note to send again, which is in words under the bar.
 * `full` as in `ContinueFreshBar`; `pressing` and `cancelling` say that the request is being sent.
 */
export function continueFreshIcon(
  view: ContinueFreshView,
  { full, pressing, cancelling }: { full: boolean; pressing: boolean; cancelling: boolean },
): BarIcon | null {
  if (!view.button) return null
  if (view.cancel) {
    return {
      icon: 'close',
      label: cancelling ? CANCELLING_LABEL : CANCEL_LABEL,
      detail: null,
      disabled: cancelling,
      press: 'cancel',
    }
  }
  if (view.busy) {
    // Too late to cancel: it only says what goes on, which is the button's words.
    return {
      icon: 'note',
      label: PRESS_LABEL,
      detail: view.button.label,
      disabled: true,
      press: null,
    }
  }
  return {
    icon: 'note',
    label: PRESS_LABEL,
    detail: view.button.why ?? (full ? 'Context is getting full' : null),
    disabled: view.button.disabled || pressing,
    press: 'continue',
  }
}

/** Longer than a double tap or a double click takes. */
const DOUBLE_TAP_MS = 500

/**
 * Whether a press at `now` is the second of a double tap, after the one taken at `takenAt`, in the
 * same milliseconds. It must do nothing, as the icon may mean something else by then.
 */
export function isSecondTap(takenAt: number | undefined, now: number): boolean {
  return takenAt !== undefined && now - takenAt < DOUBLE_TAP_MS
}
