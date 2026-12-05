/**
 * A Workflow's settings and Grants: reading them from its file's text, and the edits that the
 * fields of the editor's settings panel make.
 */
import { parseDocument } from 'yaml'
// The `.ts` extension lets node's test runner load this file.
import { removeItem } from './fieldEdits.ts'
import type { Edit, Path } from './yamlEdit.ts'

/** A part of the settings as the file has it, or why it can only be edited as YAML. */
export type Section<T> = { value: T; reason: null } | { value: null; reason: string }

export type Trigger = { label: string | null; enabled: boolean }

export type Grant = {
  name: string
  domains: string[]
  read: string[]
  webTools: boolean
  unixSockets: boolean
  /** As it is written, or null. */
  commandMinutes: string | null
}

export type Settings = {
  name: Section<string | null>
  description: Section<string | null>
  projects: Section<string[]>
  trigger: Section<Trigger | null>
  grants: Section<Grant[]>
}

/** Why a part isn't shown; the message is for you. */
class Misshapen extends Error {
  constructor(where: string, what: string) {
    super(`\`${where}\` ${what}, so edit it in the YAML view.`)
  }
}

type Mapping = Record<string, unknown>

const text = (value: unknown, where: string): string | null => {
  if (value === null || value === undefined) return null
  if (typeof value === 'object') throw new Misshapen(where, 'is not a single value')
  return String(value)
}

const texts = (value: unknown, where: string): string[] => {
  if (value === null || value === undefined) return []
  if (!Array.isArray(value)) throw new Misshapen(where, 'is not a list')
  return value.map((item, index) => text(item, `${where}[${index}]`) ?? '')
}

const mapping = (value: unknown, where: string): Mapping | null => {
  if (value === null || value === undefined) return null
  if (typeof value !== 'object' || Array.isArray(value)) {
    throw new Misshapen(where, 'is not a mapping')
  }
  return value as Mapping
}

const flag = (value: unknown, where: string, standard: boolean): boolean => {
  if (value === null || value === undefined) return standard
  if (typeof value !== 'boolean') throw new Misshapen(where, 'is not true or false')
  return value
}

function section<T>(read: () => T): Section<T> {
  try {
    return { value: read(), reason: null }
  } catch (error) {
    if (error instanceof Misshapen) return { value: null, reason: error.message }
    throw error
  }
}

const trigger = (value: unknown): Trigger | null => {
  const found = mapping(value, 'trigger')
  return (
    found && {
      label: text(found.label, 'trigger.label'),
      enabled: flag(found.enabled, 'trigger.enabled', true),
    }
  )
}

const grants = (value: unknown): Grant[] =>
  Object.entries(mapping(value, 'grants') ?? {}).map(([name, written]) => {
    const where = `grants.${name}`
    const grant = mapping(written, where) ?? {}
    return {
      name,
      domains: texts(grant.domains, `${where}.domains`),
      read: texts(grant.read, `${where}.read`),
      webTools: flag(grant.web_tools, `${where}.web_tools`, false),
      unixSockets: flag(grant.unix_sockets, `${where}.unix_sockets`, false),
      commandMinutes: text(grant.command_minutes, `${where}.command_minutes`),
    }
  })

/** The file's own mapping, or why there is none to read. */
function readFile(source: string): Section<Mapping> {
  const document = parseDocument(source, { schema: 'core' })
  return section(() => {
    if (document.errors.length === 0) {
      try {
        const found = mapping(document.toJS() ?? {}, 'The file')
        if (found) return found
      } catch (error) {
        // Aliases that lead nowhere, or repeat too much.
        if (!(error instanceof ReferenceError)) throw error
      }
    }
    throw new Misshapen('The file', "can't be read")
  })
}

export function readSettings(source: string): Settings {
  const file = readFile(source)
  const part = <T>(read: (file: Mapping) => T): Section<T> =>
    file.value ? section(() => read(file.value)) : { value: null, reason: file.reason! }
  return {
    name: part((f) => text(f.name, 'name')),
    description: part((f) => text(f.description, 'description')),
    projects: part((f) => texts(f.projects, 'projects')),
    trigger: part((f) => trigger(f.trigger)),
    grants: part((f) => grants(f.grants)),
  }
}

/** Add `name` to the list at `path`, or take it from it. An `optional` list goes when empty. */
export function choiceEdit(
  path: Path,
  chosen: string[],
  name: string,
  take: boolean,
  optional = false,
): Edit {
  if (take) return { op: 'insert', path, value: name }
  return removeItem(path, chosen.indexOf(name), chosen.length, optional)
}

/** Write a true-or-false field, which is left out of the file where it says what is `standard`. */
export const flagEdit = (path: Path, on: boolean, standard: boolean): Edit =>
  on === standard ? { op: 'remove', path } : { op: 'set', path, value: on }

/** Add a Trigger, whose label is to be filled in. */
export const addTrigger = (): Edit => ({ op: 'set', path: ['trigger'], value: { label: '' } })

export const removeTrigger = (): Edit => ({ op: 'remove', path: ['trigger'] })

/** Why a Grant can't be called `name`, beside those there are, or null where it can. */
export function grantNameProblem(name: string, taken: string[]): string | null {
  // As `$defs.name` of the file's schema.
  if (!/^[A-Za-z][A-Za-z0-9_-]*$/.test(name)) {
    return "A Grant's name begins with a letter and holds only letters, digits, `_` and `-`."
  }
  return taken.includes(name) ? `There is already a Grant \`${name}\`.` : null
}

/** Define a Grant that as yet widens nothing. */
export const addGrant = (name: string): Edit => ({
  op: 'set',
  path: ['grants', name],
  value: {},
})

/** Give a Grant another name. The Steps that name it are left as they are. */
export const renameGrant = (name: string, to: string): Edit => ({
  op: 'rename',
  path: ['grants', name],
  to,
})

/** Remove one of `count` Grants, `grants` going with the last. */
export const removeGrant = (name: string, count: number): Edit =>
  removeItem(['grants'], name, count, true)

/** Write a timeout as typed, or give null where that is no number yet. */
export function minutesEdit(path: Path, written: string): Edit | null {
  if (written === '') return { op: 'remove', path }
  const value = Number(written)
  // A number that JavaScript writes with an exponent would be read as text.
  if (!/^(\d+\.?\d*|\.\d+)$/.test(written) || String(value).includes('e')) return null
  return { op: 'set', path, value }
}
