import type { CSSProperties } from 'react'
import { LAYERS } from './layers.ts'

export type DialogProps = { className?: string; style: CSSProperties }

/** What `useDialogProps` gives a dialog in each layout. Pure, so it is tested. */
export function dialogPropsFor(narrow: boolean, top: string): DialogProps {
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
