import type { Place } from './navPlace.ts'

/** A control of the header, the Project switcher and the Sessions list's button apart. */
export type HeaderControl = Place | 'focusView' | 'notifications'

/** The wide header's navigation group, in the order shown. */
export const WIDE_NAV = ['desk', 'board', 'workflows', 'inbox'] as const

/**
 * The rows of the header's menu, in the order shown, in groups with a thin line between them: what
 * is behind **More** in the wide layout, and in the phone layout's **Menu** (`phone`) also what the
 * wide header shows itself, but not **Workflows**, which is a bottom tab there. Before the first
 * Project (`hasProjects` false) there are none to add to or edit.
 */
export function menuGroups(hasProjects: boolean, phone: boolean): HeaderControl[][] {
  return [
    ...(phone ? [['desk', 'board', 'focusView', 'inbox'] as const, ['notifications'] as const] : []),
    ...(hasProjects ? [['newProject', 'editProject'] as const] : []),
    ['archivedProjects', 'settings'] as const,
  ].map((group) => [...group])
}

/**
 * Whether the header has the **Capture idea** button: in the phone layout (`narrow`), and with
 * touch input at any width, where there may be no keyboard for the `i` key. The Inbox's empty
 * text asks the same.
 */
export function hasCaptureButton(narrow: boolean, touch: boolean): boolean {
  return narrow || touch
}
