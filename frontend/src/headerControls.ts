/** A control of the board's header, the Project switcher and the Sessions list's button apart. */
export type HeaderControl =
  | 'desk'
  | 'board'
  | 'focusView'
  | 'inbox'
  | 'notifications'
  | 'workflows'
  | 'newProject'
  | 'editProject'
  | 'archivedProjects'
  | 'settings'

/**
 * The header's controls, each list in the order shown: `direct` are those used often, and `rare`
 * the others. In the wide layout `direct` sit in the header itself and `rare` behind its **More**
 * menu; the phone layout's **Menu** holds both, `direct` first, but not **Workflows**, which is a
 * bottom tab there (`phone` true). Before the first Project
 * (`hasProjects` false) there are none to add to or edit.
 */
export function headerControls(hasProjects: boolean, phone = false): {
  direct: HeaderControl[]
  rare: HeaderControl[]
} {
  const projectControls: HeaderControl[] = hasProjects ? ['newProject', 'editProject'] : []
  return {
    direct: ['desk', 'board', 'focusView', 'inbox', 'notifications'],
    rare: [...(phone ? [] : (['workflows'] as const)), ...projectControls, 'archivedProjects', 'settings'],
  }
}

/**
 * Whether the header has the **Capture idea** button: in the phone layout (`narrow`), and with
 * touch input at any width, where there may be no keyboard for the `i` key. The Inbox's empty
 * text asks the same.
 */
export function hasCaptureButton(narrow: boolean, touch: boolean): boolean {
  return narrow || touch
}
