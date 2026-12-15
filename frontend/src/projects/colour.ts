/** One of the colours offered for a Project, which is also one the automatic choice goes through. */
export type Preset = { name: string; value: string }

/** The six preset colours, in the order the automatic choice gives them out, by id. */
export const PRESETS: readonly Preset[] = [
  { name: 'Cyan', value: '#67e8f9' },
  { name: 'Copper', value: '#c2855a' },
  { name: 'Lavender', value: '#c4b5fd' },
  { name: 'Lime', value: '#bef264' },
  { name: 'Fuchsia', value: '#e879f9' },
  { name: 'Sand', value: '#f5d9b0' },
]

/** The background of a Card, `--raised-bg` in index.css, which a Project's colour is read on. */
export const CARD_BACKGROUND = '#1f2340'

/** A colour the app already gives a state, as index.css has it. */
export type StateColour = { value: string; hue: string; state: string }

/** The colours of the states a Project's colour could be mistaken for, in index.css. */
export const STATE_COLOURS: Record<string, StateColour> = {
  '--danger': { value: '#fb7185', hue: 'red', state: 'Failed' },
  '--warning': { value: '#fbbf24', hue: 'amber', state: 'Needs input' },
  '--state-working': { value: '#60a5fa', hue: 'blue', state: 'Running' },
  '--state-ready': { value: '#34d399', hue: 'green', state: 'Ready' },
}

/** The lowest contrast WCAG asks of text of normal size. */
const LEGIBLE = 4.5

/** How near, in OKLab, a colour is to a state colour before the two are easy to mix up. */
const LIKE_STATE = 0.11

type Rgb = [number, number, number]

const toRgb = (hex: string): Rgb => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255) as Rgb

const toHex = (rgb: Rgb) =>
  '#' +
  rgb
    .map((c) =>
      Math.round(Math.min(1, Math.max(0, c)) * 255)
        .toString(16)
        .padStart(2, '0'),
    )
    .join('')

const linear = (c: number) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)

const luminance = (hex: string) => {
  const [r, g, b] = toRgb(hex).map(linear)
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

/** The WCAG contrast ratio of two `#rrggbb` colours, from 1 to 21. */
export function contrast(a: string, b: string): number {
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (light + 0.05) / (dark + 0.05)
}

/** Whether a Card's background shows the colour well enough to read the Project's name in it. */
export const isLegible = (colour: string) => contrast(colour, CARD_BACKGROUND) >= LEGIBLE

/** The colour mixed with white by the least that makes it legible; as it is if it already is. */
export function lighterShade(colour: string): string {
  const rgb = toRgb(colour)
  for (let step = 0; step <= 100; step++) {
    const shade = toHex(rgb.map((c) => c + (1 - c) * (step / 100)) as Rgb)
    if (isLegible(shade)) return shade
  }
  return '#ffffff'
}

/** A colour in OKLab, whose distances follow how different two colours look. */
function oklab(hex: string): Rgb {
  const [r, g, b] = toRgb(hex).map(linear)
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
  return [
    0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
    0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s,
  ]
}

const distance = (a: string, b: string) => {
  const [x, y] = [oklab(a), oklab(b)]
  return Math.hypot(x[0] - y[0], x[1] - y[1], x[2] - y[2])
}

/** The state colour the colour is close to (the nearest one), or null if it is close to none. */
export function stateLike(colour: string): StateColour | null {
  let found: StateColour | null = null
  let nearest = LIKE_STATE
  for (const state of Object.values(STATE_COLOURS)) {
    const d = distance(colour, state.value)
    if (d <= nearest) {
      found = state
      nearest = d
    }
  }
  return found
}

/** A Project's colour: the one it was given, or else one of the presets by its id. */
export const projectColour = (project: { id: number; colour: string | null }) =>
  project.colour ?? PRESETS[(project.id - 1) % PRESETS.length].value

/** Marks an element as a Project's: its styles read the colour from `--project-colour`. */
export const projectColourStyle = (project: { id: number; colour: string | null }) => ({
  '--project-colour': projectColour(project),
})
