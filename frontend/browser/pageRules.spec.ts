// The rules of docs/ui-patterns.md that every page must keep: docs/testing.md#page-rules.
import { expect, test } from './fixtures.ts'
import { againstKnown, type Width } from './knownFailures.ts'
import { GROUPS } from './pages.ts'
import { smallControls, tabWalk, type Fault } from './rules.ts'
import { Visit } from './visit.ts'

// A step that fails must not take the whole test's time with it.
test.use({ actionTimeout: 10_000, contextOptions: { reducedMotion: 'reduce' } })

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
          visit.faults.push(...(await tabWalk(page, surface.scope, surface.keepsTab)))
          if (visit.phone) visit.faults.push(...(await smallControls(page, surface.scope)))
        }
        await surface.close?.(visit)
        found[surface.name] = visit.faults
      })
    }
    const wrong = againstKnown(found, width)
    if (process.env.PAGE_RULES_FOUND) console.log(JSON.stringify({ width, found }))
    expect(wrong, wrong.join('\n')).toEqual([])
  })
}
