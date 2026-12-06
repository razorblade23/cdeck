/** Reading a Workflow file's text, and what is found in it. */
import { parseDocument } from 'yaml'

/** The document of the text, with only `true` and `false` booleans, as cdeck reads them. */
export const parseCore = (text: string) => parseDocument(text, { schema: 'core' })

export type Mapping = Record<string, unknown>

export const isMapping = (value: unknown): value is Mapping =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

/** The mapping, or an empty one for anything else. */
export const mapping = (value: unknown): Mapping => (isMapping(value) ? value : {})

/** A single value as text, or null for none or for what holds others. */
export const textOr = (value: unknown): string | null =>
  value === null || value === undefined || typeof value === 'object' ? null : String(value)

/** The items of a list as text, or none for anything else. */
export const texts = (value: unknown): string[] =>
  Array.isArray(value) ? value.map((item) => textOr(item) ?? '') : []
