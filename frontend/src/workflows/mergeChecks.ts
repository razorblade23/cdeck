/**
 * A Merge step's `reviewed:` and `tested:` (ADR-0073) on its card: they are changed only in the
 * file, so the editor only says what they name.
 */
// The `.ts` extension lets node's test runner load this file.
import { isMapping, texts } from './yamlValues.ts'
import type { TreeStep, WrittenField } from './stepTree.ts'

/** One `<step>.<field>`, or `{value, in}` with the words that mean yes. */
function named(one: unknown): string | null {
  if (typeof one === 'string') return one || null
  if (!isMapping(one) || typeof one.value !== 'string' || !one.value) return null
  const words = texts(one.in).join(' or ')
  return words ? `${one.value} is ${words}` : one.value
}

function said(field: WrittenField): string {
  let written: unknown = field.value
  try {
    written = JSON.parse(field.value)
  } catch {
    // a single name is written as it is, not as JSON
  }
  const all = (Array.isArray(written) ? written : [written]).map(named)
  return all.every((one) => one !== null) ? all.join(', ') : field.value
}

export function checkFacts(step: TreeStep): { label: string; value: string }[] {
  return [
    ['reviewed', 'Reviewed by'],
    ['tested', 'Tested by'],
  ].flatMap(([key, label]) => {
    const field = step.fields.find((found) => found.key === key)
    return field ? [{ label, value: said(field) }] : []
  })
}
