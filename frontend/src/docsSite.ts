import type { StepKind } from './workflows/stepTree'

/** The public docs, for people. It ends in a slash, so that a page is `${DOCS_URL}steps/agent/`. */
export const DOCS_URL = 'https://razorblade23.github.io/cdeck/'

/** How to have an Agent update your copies of the shipped Workflows. */
export const UPDATE_COPIES_URL = `${DOCS_URL}workflows/update-copies/`

/** The public page about one kind of Step. */
export const stepDocsUrl = (kind: StepKind) => `${DOCS_URL}steps/${kind}/`
