/**
 * Reading ahead (ADR-0082): each time Intake is opened, the page asks cdeck once to read the texts of
 * its Linked Tasks, so that the first opening of one doesn't wait for GitHub.
 */

/** What says whether the Board shows the Cards of Intake. */
export type IntakeView = {
  /** Intake holds a Task, without which it has neither a button nor a tab. */
  hasIntake: boolean
  /** In the phone layout, which shows Intake by its tab, and the wide one by unfolding it. */
  narrow: boolean
  tab: string
  unfolded: boolean
}

/** Told of each view in turn, calls `ask` for one that opens Intake. */
export function onEachOpening(ask: () => void): (view: IntakeView) => void {
  let open = false
  return ({ hasIntake, narrow, tab, unfolded }) => {
    const now = hasIntake && (narrow ? tab === 'intake' : unfolded)
    if (now && !open) ask()
    open = now
  }
}
