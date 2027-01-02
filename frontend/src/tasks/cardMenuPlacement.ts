type Box = { left: number; right: number; top: number; bottom: number }

/** How far a Card's menu stands off its button. */
const GAP = 4
/** The room a menu is given below before it looks above, where what it holds can unfold. */
const ROOMY = 360

/**
 * Where a Card's menu goes by its button, inside `bounds`: under it and ending at its right edge,
 * or moved by `shift` to the right, or left where negative, to stay inside. It opens upwards where
 * there isn't room for it below and there is more above, and is never taller than the room it has.
 * `unfolds` is for a menu that can grow once open, which then isn't squeezed in under its button.
 */
export function cardMenuPlacement(
  button: Box,
  menu: { width: number; height: number },
  bounds: Box,
  unfolds = false,
): { up: boolean; shift: number; maxHeight: number } {
  const below = bounds.bottom - button.bottom - GAP
  const above = button.top - GAP - bounds.top
  const wanted = unfolds ? Math.max(menu.height, ROOMY) : menu.height
  const up = below < wanted && above > below
  const left = button.right - menu.width
  const shift = left < bounds.left ? bounds.left - left : Math.min(0, bounds.right - button.right)
  return { up, shift, maxHeight: Math.max(0, up ? above : below) }
}
