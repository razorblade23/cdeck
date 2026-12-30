import { dialogPropsFor, type DialogProps } from './dialogPlacement'
import { useNarrowScreen } from './layout'

/**
 * The `className` and `style` of a `<dialog>`, which lies `top` down the window and ends above its
 * bottom edge, scrolling what doesn't fit. In the phone layout it instead spans the window's
 * width and is as tall as the window allows, which the on-screen keyboard shrinks.
 */
export function useDialogProps(top = '20%'): DialogProps {
  return dialogPropsFor(useNarrowScreen(), top)
}
