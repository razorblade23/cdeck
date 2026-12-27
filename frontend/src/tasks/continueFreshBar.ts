import type { components } from '../api/schema.d.ts'

type LiveSession = components['schemas']['LiveSessionRead']

/** What is read of a live Session to decide what a bar shows of Continue fresh. */
export type BarSession = Pick<LiveSession, 'continue_fresh' | 'usage'>

export type OfferSetting = components['schemas']['ContinueFreshOfferRead']

export type ContinueFreshBar = {
  /** Context use has reached the threshold: the figure is amber, with the button beside it. */
  full: boolean
  /** Whether the bar shows Continue fresh at all. */
  shown: boolean
}

/** The states a Continue fresh ends in with nothing left to show for it in a bar. */
const OVER = ['note_saved', 'done']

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
  const state: string | undefined = progress?.state
  const going =
    state !== undefined &&
    !OVER.includes(state) &&
    !(state === 'stopped' && progress?.reason?.code === 'cancelled')
  return { full, shown: full || going }
}
