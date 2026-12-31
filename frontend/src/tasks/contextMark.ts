import { usageFigures, type SessionUsage } from '../usage/figures.ts'
import { continueFreshBar, type BarSession, type OfferSetting } from './continueFreshBar.ts'

/** What is read of a live Session to show its Context use in the Task panel. */
export type ContextMarkOf = BarSession & SessionUsage

export type ContextMark = {
  /** As it reads: `Ctx 42%`. */
  text: string
  /** As assistive technology hears it: `Context 42%`. */
  spoken: string
  /** Amber, as in the bars. */
  full: boolean
}

/**
 * The Context figure beside Continue fresh in the Task panel, for the Task's live Session
 * `session`, undefined for none, with the offer set as `setting`, undefined until it is read.
 * Null without a Session or while its Context is unknown.
 */
export function contextMark(
  session: ContextMarkOf | undefined,
  setting: OfferSetting | undefined,
): ContextMark | null {
  if (!session) return null
  // Without the plan limits the Context figure is all there is, and no time is read.
  const figure = (short: boolean) =>
    usageFigures([session], session.task_id, 0, undefined, short, 'none')
      .map(({ label, percentage }) => `${label} ${percentage}%`)
      .at(0)
  const text = figure(true)
  const spoken = figure(false)
  if (text === undefined || spoken === undefined) return null
  return { text, spoken, full: continueFreshBar(session, setting).full }
}
