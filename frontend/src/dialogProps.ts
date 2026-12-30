import type { CSSProperties } from 'react'
import { LAYERS } from './layers'
import { useNarrowScreen } from './layout'

/**
 * The `className` and `style` of a `<dialog>`, which lies `top` down the window and ends above its
 * bottom edge, scrolling what doesn't fit. In the phone layout it instead spans the window's
 * width and is as tall as the window allows, which the on-screen keyboard shrinks.
 */
export function useDialogProps(top = '20%'): { className?: string; style: CSSProperties } {
  const narrow = useNarrowScreen()
  if (!narrow) {
    return {
      style: {
        position: 'fixed',
        top,
        maxHeight: `calc(100% - ${top} - 1rem)`,
        overflowY: 'auto',
        overscrollBehavior: 'contain',
        zIndex: LAYERS.wideDialog,
        padding: '1rem',
      },
    }
  }
  return {
    className: 'fits-phone',
    style: {
      position: 'fixed',
      top: '0.5rem',
      width: 'calc(100% - 1rem)',
      maxHeight: 'calc(100% - 1rem)',
      overflowY: 'auto',
      overscrollBehavior: 'contain',
      overflowWrap: 'anywhere',
      zIndex: LAYERS.phoneDialog,
      padding: '1rem',
    },
  }
}
