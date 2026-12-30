import assert from 'node:assert/strict'
import { test } from 'node:test'
import { dialogPropsFor } from './dialogPlacement.ts'

// The Run window's `top`, and the default of `useDialogProps`.
for (const top of ['10%', '20%']) {
  test(`in the wide layout a dialog ${top} down ends above the window's bottom edge and scrolls`, () => {
    const { style } = dialogPropsFor(false, top)
    assert.equal(style.top, top)
    assert.equal(style.maxHeight, `calc(100% - ${top} - 1rem)`)
    assert.equal(style.overflowY, 'auto')
    assert.equal(style.overscrollBehavior, 'contain')
  })

  test(`in the phone layout a dialog fills the window and scrolls, though ${top} is asked for`, () => {
    const { className, style } = dialogPropsFor(true, top)
    assert.equal(className, 'fits-phone')
    assert.equal(style.top, '0.5rem')
    assert.equal(style.maxHeight, 'calc(100% - 1rem)')
    assert.equal(style.overflowY, 'auto')
  })
}
