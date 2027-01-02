// The Board as a user gets about it, at both widths.
import type { Page } from '@playwright/test'

export async function openBoard(page: Page, project: string) {
  await page.goto('/board')
  await page.getByLabel('Project', { exact: true }).selectOption({ label: project })
}

/** At a phone's width one Column shows at a time, besides Now: this brings the one named up. */
export async function showColumn(page: Page, isMobile: boolean, name: 'Next' | 'Later' | 'Done') {
  if (isMobile) await page.getByRole('button', { name: new RegExp(`^${name} \\(`) }).click()
}

/** The Card of a Task, with its actions. */
export function wholeCard(page: Page, title: string) {
  return page.locator('li', { has: card(page, title) })
}

/** The button of a Task's Card that opens the Task. */
export function card(page: Page, title: string) {
  return page.getByRole('button', { name: new RegExp(`T-\\d+ ${title}$`) })
}
