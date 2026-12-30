/**
 * The kinds of Step Add Step offers, grouped, with the text the schema gives each. None of the text
 * is written in the editor: it is read from the Workflow schema cdeck serves.
 */
import { KIND_LABELS } from './stepCard.ts'
import type { AddableKind } from './stepOps.ts'

/** The part of the served Workflow schema this reads. */
export type KindSchema = {
  'x-groups'?: string[]
  $defs?: Record<string, SchemaNode & { 'x-group'?: string; description?: string; 'x-use-when'?: string }>
}

/** A field of a Step, or the Step: `x-names-step` marks one whose value names another Step. */
export type SchemaNode = {
  'x-names-step'?: boolean
  /** A block several kinds share, such as `#/$defs/when`. */
  $ref?: string
  properties?: Record<string, unknown>
  /** What each item is, of a field that may be a list. */
  items?: unknown
}

export type KindChoice = { kind: AddableKind; label: string; description: string; useWhen: string }
export type KindGroup = { group: string; kinds: KindChoice[] }

/** The addable kinds by group, in the schema's order of groups; empty groups are left out. */
export function kindChoices(schema: KindSchema, addable: readonly AddableKind[]): KindGroup[] {
  const defs = schema.$defs ?? {}
  return (schema['x-groups'] ?? [])
    .map((group) => ({
      group,
      kinds: addable
        .filter((kind) => defs[kind]?.['x-group'] === group)
        .map((kind) => ({
          kind,
          label: KIND_LABELS[kind],
          description: defs[kind]?.description ?? '',
          useWhen: defs[kind]?.['x-use-when'] ?? '',
        })),
    }))
    .filter((g) => g.kinds.length > 0)
}
