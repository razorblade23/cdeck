/**
 * A Step's `when` (ADR-0080) on its card: it is changed only in the file, so the editor only says
 * what it asks.
 */
// The `.ts` extension lets node's test runner load this file.
import { mapping, texts } from './yamlValues.ts'
import type { TreeStep } from './stepTree.ts'

/** What the card says of the Step's `when`, or null where it has none or one that can't be read. */
export function whenLine(step: TreeStep): string | null {
  const written = step.fields.find((field) => field.key === 'when')
  if (!written) return null
  try {
    const when = mapping(JSON.parse(written.value))
    const value = typeof when.value === 'string' && when.value ? when.value : 'a value'
    const values = texts(when.in).map((v) => `\`${v}\``).join(' or ') || 'a value'
    return `Runs only when \`${value}\` is ${values}`
  } catch {
    return null
  }
}
