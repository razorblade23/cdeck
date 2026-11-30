// PROTOTYPE, throwaway. A Project's colour, assigned from its id, as a hue for the variants.
import type { CSSProperties } from 'react'

export const projectHue = (projectId: number) =>
  ({ '--ph': Math.round((projectId * 137.5 + 60) % 360) }) as CSSProperties
