// The page being checked, and the presses that must not lose the focus.
import { expect, type Locator, type Page } from '@playwright/test'
import type { Cdeck } from './cdeck.ts'
import { lostFocus, type Fault } from './rules.ts'

type Outcome = { shows?: Locator | Locator[]; hides?: Locator }

export class Visit {
  faults: Fault[] = []
  readonly page: Page
  readonly cdeck: Cdeck
  readonly phone: boolean

  constructor(page: Page, cdeck: Cdeck, phone: boolean) {
    this.page = page
    this.cdeck = cdeck
    this.phone = phone
  }

  async goto(path: string) {
    await this.page.goto(path)
    await this.settled()
  }

  /** Until nothing on the page still says it is loading. */
  async settled() {
    await expect(this.page.getByText('Loading…')).toHaveCount(0)
  }

  /** Until all of these are on the page, and nothing there still says it is loading. */
  async shows(content: Locator[]) {
    for (const one of content) await expect(one).toBeVisible()
    await this.settled()
  }

  /** Presses a control with the keyboard; the focus must not be on the body afterwards. */
  async press(control: Locator, what: string, outcome: Outcome) {
    await control.press('Enter')
    await this.after(what, outcome)
  }

  async pressKey(key: string, what: string, outcome: Outcome) {
    await this.page.keyboard.press(key)
    await this.after(what, outcome)
  }

  private async after(what: string, { shows, hides }: Outcome) {
    if (hides) await expect(hides).toBeHidden()
    await this.shows([shows ?? []].flat())
    this.faults.push(...(await lostFocus(this.page, what)))
  }
}
