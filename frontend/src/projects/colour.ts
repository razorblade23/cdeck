/** How many Project colours there are: `--project-colour-1` and on, in index.css. */
const COLOURS = 6

/** A Project's colour, which goes by its id alone, so that nothing about it has to be kept. */
export const projectColour = (projectId: number) =>
  `var(--project-colour-${((projectId - 1) % COLOURS) + 1})`

/** Marks an element as a Project's: its styles read the colour from `--project-colour`. */
export const projectColourStyle = (projectId: number) => ({
  '--project-colour': projectColour(projectId),
})
