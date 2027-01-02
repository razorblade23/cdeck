// The rules of docs/ui-patterns.md that every page must keep: docs/testing.md#page-rules.
import { expect, test } from './fixtures.ts'
import { againstKnown, KNOWN_FAILURES, unmatched, type Width } from './knownFailures.ts'
import { GROUPS } from './pages.ts'
import { smallControls, tabWalk, type Fault } from './rules.ts'
import { Visit } from './visit.ts'

// A step that fails must not take the whole test's time with it.
test.use({ actionTimeout: 10_000, contextOptions: { reducedMotion: 'reduce' } })

test('every known failure names a page that is checked', () => {
  expect(unmatched(KNOWN_FAILURES, GROUPS)).toEqual([])
})

for (const group of GROUPS) {
  test(`the ${group.name} pages keep the rules`, async ({ page, cdeck }, testInfo) => {
    test.setTimeout(180_000)
    const width = testInfo.project.name as Width
    if (group.setup) await cdeck.sh(group.setup)
    const visit = new Visit(page, cdeck, width === 'phone')
    const found: Record<string, Fault[]> = {}
    for (const surface of group.surfaces) {
      if (surface.width && surface.width !== width) continue
      await test.step(surface.name, async () => {
        visit.faults = []
        await surface.open(visit)
        if (!surface.pressesOnly) {
          const modal = surface.modal === 'phone' ? visit.phone : surface.modal
          const { scope, keepsTab } = surface
          // Before the walk, which closes a menu that goes when the focus leaves it.
          if (visit.phone) visit.faults.push(...(await smallControls(page, surface.scope)))
          const before = visit.faults
          // Opening it again clears what its first opening found.
          const reopen = () => surface.open(visit)
          visit.faults = [...before, ...(await tabWalk(page, scope, { keepsTab, modal, reopen }))]
        }
        await surface.close?.(visit)
        found[surface.name] = visit.faults
      })
    }
    const wrong = againstKnown(found, width)
    expect(wrong, wrong.join('\n')).toEqual([])
  })
}
