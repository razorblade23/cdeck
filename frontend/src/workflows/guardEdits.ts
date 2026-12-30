/**
 * A Guard (ADR-0063) in the editor: what a Step's Guard says, what it may name, the edits that
 * add, change and remove it, and the file's version, which says whether a Guard is allowed.
 */
// The `.ts` extension lets node's test runner load this file.
import { chooseItem } from './fieldEdits.ts'
import { conditionView } from './conditionEdits.ts'
import { mapping, parseCore, texts } from './yamlValues.ts'
import type { StepKind, TreeStep } from './stepTree.ts'
import type { Edit, Path, Value } from './yamlEdit.ts'

/** The kinds of Step a Guard may be on. */
export const GUARDED: readonly StepKind[] = ['agent', 'model', 'condition', 'gate', 'repeat']

/** The versions of the format the editor can write. */
export const VERSIONS = ['1', '2'] as const

/** What a Guard says: the one field it tests with the values that let the Run carry on. */
export type Guard = { field: string; values: string[]; otherwise: string }

/** A field of the Step's output a Guard may name, with the values it takes. */
/** `boolean` is set where the file writes the values as true and false, not as text. */
export type GuardField = { name: string; values: string[]; boolean?: true }

export const isGuarded = (step: TreeStep): boolean => GUARDED.includes(step.kind)

/** The file's version as written (`1` where it says nothing), or null where it is neither 1 nor 2. */
export function fileVersion(text: string): string | null {
  const written = mapping(parseCore(text).toJS({ maxAliasCount: -1 })).version
  return written === undefined || written === null ? '1' : ['1', '2'].includes(String(written)) ? String(written) : null
}

/** Whether a Guard may be added to a Step of the file: only a version 2 file allows one. */
export const guardOffered = (text: string): boolean => fileVersion(text) === '2'

export const setVersion = (version: string): Edit => ({
  op: 'set',
  path: ['version'],
  value: Number(version),
})

/** How many Guards, Repeat steps and `when`s the file's Steps have, which version 1 refuses. */
export function version2Uses(text: string): { guards: number; repeats: number; whens: number } {
  const uses = { guards: 0, repeats: 0, whens: 0 }
  const walk = (steps: unknown) => {
    for (const step of Array.isArray(steps) ? steps.map(mapping) : []) {
      if ('guard' in step) uses.guards += 1
      if ('when' in step) uses.whens += 1
      if (step.type === 'repeat') uses.repeats += 1
      walk(step.otherwise)
      walk(step.steps)
      for (const branch of Object.values(mapping(step.cases))) walk(branch)
    }
  }
  walk(mapping(parseCore(text).toJS({ maxAliasCount: -1 })).steps)
  return uses
}

/** How many Guards the file's Steps carry, which a version 1 file would refuse. */
export function guardCount(text: string): number {
  return version2Uses(text).guards
}

/** What a version 1 file says wrong in using what only version 2 has; null where it uses none. */
export function version1Warning(text: string): string | null {
  const { guards, repeats, whens } = version2Uses(text)
  const found = []
  if (guards > 0) found.push(guards === 1 ? 'A Step has a Guard' : `${guards} Steps have Guards`)
  if (repeats > 0) found.push(repeats === 1 ? 'A Step is a Repeat' : `${repeats} Steps are Repeats`)
  if (whens > 0) found.push(whens === 1 ? 'A Step has a `when`' : `${whens} Steps have a \`when\``)
  if (found.length === 0) return null
  const few = guards + repeats + whens === 1
  return `${found.join(' and ')}, which version 1 refuses. Set version 2 or remove ${few ? 'it' : 'them'}.`
}

/** The Guard a Step's file text has, or null where it has none or one that isn't a single test. */
export function readGuard(step: TreeStep): Guard | null {
  const written = step.fields.find((field) => field.key === 'guard')
  if (!written) return null
  try {
    const guard = mapping(JSON.parse(written.value))
    const when = Object.entries(mapping(guard.when))
    const [field, values] = when[0] ?? ['', []]
    return {
      field,
      values: texts(values),
      otherwise: typeof guard.otherwise === 'string' ? guard.otherwise : '',
    }
  } catch {
    return null
  }
}

/** A Guard as the card says it, with its message. */
export function guardLine(guard: Guard): string {
  const values = guard.values.map((value) => `\`${value}\``).join(' or ') || 'a value'
  const message = guard.otherwise ? `otherwise: ${guard.otherwise}` : 'otherwise: no message yet'
  return `Carries on when \`${guard.field || 'a field'}\` is ${values}; ${message}`
}

/** What a Step's Guard may name: its output's choice fields, a Gate's `answer`, a Condition's `value`. */
export function guardFields(text: string, step: TreeStep): GuardField[] {
  switch (step.kind) {
    case 'gate':
      return [{ name: 'answer', values: [...new Set(step.answers.filter(Boolean))] }]
    case 'repeat':
      // Whether `until` matched; written as booleans.
      return [{ name: 'met', values: ['true', 'false'], boolean: true }]
    case 'condition': {
      const choices = conditionView(text, step).choices
      return choices ? [{ name: 'value', values: choices }] : []
    }
    case 'agent':
    case 'model': {
      const file = mapping(parseCore(text).toJS({ maxAliasCount: -1 }))
      let node: unknown = file
      for (const key of step.path) node = (node as Record<string, unknown> | undefined)?.[String(key)]
      const properties = mapping(mapping(mapping(node).output).properties)
      return Object.entries(properties).flatMap(([name, schema]) => {
        const values = mapping(schema).enum
        return Array.isArray(values) ? [{ name, values: texts(values) }] : []
      })
    }
    default:
      return []
  }
}

/** Give the Step a Guard on `field` that lets its first value carry on, with a message to edit. */
const written = (field: GuardField, values: string[]): Value[] =>
  field.boolean ? values.map((value) => value === 'true') : values

export const addGuard = (step: TreeStep, field: GuardField): Edit => ({
  op: 'set',
  path: [...step.path, 'guard'],
  value: {
    when: { [field.name]: written(field, field.values.slice(0, 1)) },
    otherwise: `The Run stopped at ${step.id}.`,
  },
})

/** Have the Guard test another field, which lets its first value carry on. */
export const setGuardField = (step: TreeStep, field: GuardField, otherwise: string): Edit => ({
  op: 'set',
  path: [...step.path, 'guard'],
  value: { when: { [field.name]: written(field, field.values.slice(0, 1)) }, otherwise },
})

export const removeGuard = (step: TreeStep): Edit => ({
  op: 'remove',
  path: [...step.path, 'guard'],
})

export const guardWhenPath = (step: TreeStep, field: string): Path => [
  ...step.path,
  'guard',
  'when',
  field,
]

/** Tick or untick a value of the Guard's list, writing it as the field's values are written. */
export function chooseGuardValue(
  path: Path,
  chosen: string[],
  option: string,
  ticked: boolean,
  field: GuardField | undefined,
): Edit[] {
  if (ticked && field?.boolean) {
    return chosen.includes(option) ? [] : [{ op: 'insert', path, value: option === 'true' }]
  }
  return chooseItem(path, chosen, option, ticked)
}
