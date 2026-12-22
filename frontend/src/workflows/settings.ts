/**
 * A Workflow's settings and Grants: reading them from its file's text, and the edits that the
 * fields of the editor's settings panel make.
 */
// The `.ts` extension lets node's test runner load this file.
import { typedNumber } from './agentStep.ts'
import { removeItem, setText } from './fieldEdits.ts'
import type { Edit, Path } from './yamlEdit.ts'
import { isMapping, type Mapping, parseCore } from './yamlValues.ts'

/** A part of the settings as the file has it, or why it can only be edited as YAML. */
export type Section<T> = { value: T; reason: null } | { value: null; reason: string }

export type Trigger = { label: string | null; enabled: boolean }

export type Grant = {
  name: string
  domains: string[]
  read: string[]
  /** Variables and their paths inside the step's private cache, in the order the file has them. */
  caches: { key: string; value: string }[]
  webTools: boolean
  unixSockets: boolean
  /** As it is written, or null. */
  commandMinutes: string | null
}

/** One of the file's MCP servers (ADR-0058). */
export type McpServer = {
  name: string
  command: string[]
  /** Literal values, in the order the file has them. */
  env: { key: string; value: string }[]
  grants: string[]
  tools: string[]
}

export type Settings = {
  name: Section<string | null>
  description: Section<string | null>
  /** The file's `agent:` as written, or null. */
  agent: Section<string | null>
  projects: Section<string[]>
  trigger: Section<Trigger | null>
  grants: Section<Grant[]>
  mcpServers: Section<McpServer[]>
}

/** Why a part isn't shown; the message is for you. */
class Misshapen extends Error {
  constructor(where: string, what: string) {
    super(`\`${where}\` ${what}, so edit it in the YAML view.`)
  }
}

const asText = (value: unknown, where: string): string | null => {
  if (value === null || value === undefined) return null
  if (typeof value === 'object') throw new Misshapen(where, 'is not a single value')
  return String(value)
}

const asTexts = (value: unknown, where: string): string[] => {
  if (value === null || value === undefined) return []
  if (!Array.isArray(value)) throw new Misshapen(where, 'is not a list')
  return value.map((item, index) => asText(item, `${where}[${index}]`) ?? '')
}

const asMapping = (value: unknown, where: string): Mapping | null => {
  if (value === null || value === undefined) return null
  if (!isMapping(value)) throw new Misshapen(where, 'is not a mapping')
  return value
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
  const found = asMapping(value, 'trigger')
  return (
    found && {
      label: asText(found.label, 'trigger.label'),
      enabled: flag(found.enabled, 'trigger.enabled', true),
    }
  )
}

/** A mapping of names to single values. */
const entries = (value: unknown, where: string): { key: string; value: string }[] =>
  Object.entries(asMapping(value, where) ?? {}).map(([key, held]) => ({
    key,
    value: asText(held, `${where}.${key}`) ?? '',
  }))

const grants = (value: unknown): Grant[] =>
  Object.entries(asMapping(value, 'grants') ?? {}).map(([name, written]) => {
    const where = `grants.${name}`
    const grant = asMapping(written, where) ?? {}
    return {
      name,
      domains: asTexts(grant.domains, `${where}.domains`),
      read: asTexts(grant.read, `${where}.read`),
      caches: entries(grant.caches, `${where}.caches`),
      webTools: flag(grant.web_tools, `${where}.web_tools`, false),
      unixSockets: flag(grant.unix_sockets, `${where}.unix_sockets`, false),
      commandMinutes: asText(grant.command_minutes, `${where}.command_minutes`),
    }
  })

const mcpServers = (value: unknown): McpServer[] =>
  Object.entries(asMapping(value, 'mcp_servers') ?? {}).map(([name, written]) => {
    const where = `mcp_servers.${name}`
    const server = asMapping(written, where) ?? {}
    return {
      name,
      command: asTexts(server.command, `${where}.command`),
      env: entries(server.env, `${where}.env`),
      grants: asTexts(server.grants, `${where}.grants`),
      tools: asTexts(server.tools, `${where}.tools`),
    }
  })

/** The file's own mapping, or why there is none to read. */
function readFile(source: string): Section<Mapping> {
  const document = parseCore(source)
  return section(() => {
    if (document.errors.length === 0) {
      try {
        const found = asMapping(document.toJS() ?? {}, 'The file')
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
    name: part((f) => asText(f.name, 'name')),
    description: part((f) => asText(f.description, 'description')),
    agent: part((f) => asText(f.agent, 'agent')),
    projects: part((f) => asTexts(f.projects, 'projects')),
    trigger: part((f) => trigger(f.trigger)),
    grants: part((f) => grants(f.grants)),
    mcpServers: part((f) => mcpServers(f.mcp_servers)),
  }
}

/** Write a true-or-false field, which is left out of the file where it says what is `standard`. */
export const flagEdit = (path: Path, on: boolean, standard: boolean): Edit =>
  on === standard ? { op: 'remove', path } : { op: 'set', path, value: on }

/** Name the Agent for Steps that name none; an empty choice takes `agent:` out of the file. */
export const setFileAgent = (agent: string): Edit => setText(['agent'], agent, true)

/** Add a Trigger, whose label is to be filled in. */
export const addTrigger = (): Edit => ({
  op: 'set',
  path: ['trigger'],
  value: { label: '' },
})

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

/** A Grant's key that no MCP server may have. */
export type ServerRefusal = 'caches' | 'web_tools' | 'command_minutes'

/**
 * Which of a Grant's keys a server can't have, as the file check `_mcp_server_problem`
 * (backend, `workflows/files.py`) refuses them.
 */
export function serverRefuses(grant: Grant): ServerRefusal[] {
  const refused: ServerRefusal[] = []
  if (grant.caches.length > 0) refused.push('caches')
  if (grant.webTools) refused.push('web_tools')
  if (grant.commandMinutes !== null) refused.push('command_minutes')
  return refused
}

/** `a`, `a and b` or `a, b and c`. */
const listed = (items: string[]): string =>
  items.length < 2 ? items.join() : `${items.slice(0, -1).join(', ')} and ${items.at(-1)}`

/**
 * What a server's list of Grants offers, where `grants` is null if the file's can't be read,
 * and what it says of those it leaves out.
 */
export function serverGrantChoices(grants: Grant[] | null, chosen: string[]) {
  const options = (grants ?? [])
    .filter((grant) => serverRefuses(grant).length === 0)
    .map((grant) => grant.name)
  const leftOut = (grants ?? []).some(
    (grant) => !options.includes(grant.name) && !chosen.includes(grant.name),
  )
  return {
    options,
    leftOut: leftOut
      ? "Grants with caches, web tools or a command timeout are not listed: a server can't have those."
      : null,
    empty:
      grants === null
        ? undefined
        : grants.length > 0
          ? 'The file defines no Grant a server can take.'
          : 'The file defines no Grants.',
  }
}

const REFUSED: Record<ServerRefusal, string> = {
  caches: 'caches',
  web_tools: 'web tools',
  command_minutes: 'command timeout',
}

/** What is said beside a Grant a server has ticked, or null where nothing is wrong with it. */
export function serverGrantNote(grants: Grant[] | null, name: string): string | null {
  if (grants === null) return null
  const grant = grants.find((one) => one.name === name)
  if (!grant) return 'not defined in the file'
  const refused = serverRefuses(grant).map((key) => REFUSED[key])
  return refused.length > 0 ? `a server can't have its ${listed(refused)}` : null
}

const WARNED: Record<ServerRefusal, { what: string; undo: string }> = {
  caches: { what: 'caches', undo: 'Remove them' },
  web_tools: { what: 'web tools', undo: 'Untick them' },
  command_minutes: { what: 'a command timeout', undo: 'Clear it' },
}

/** What is said under each of a Grant's fields that a server using it can't have. */
export function grantServerWarnings(
  grant: Grant,
  servers: McpServer[] | null,
): Partial<Record<ServerRefusal, string>> {
  const users = (servers ?? [])
    .filter((server) => server.grants.includes(grant.name))
    .map((server) => `\`${server.name}\``)
  if (users.length === 0) return {}
  const one = users.length === 1
  const who = `MCP server${one ? '' : 's'} ${listed(users)} ${one ? 'uses' : 'use'} this Grant`
  const where = one ? 'the server' : 'each server'
  return Object.fromEntries(
    serverRefuses(grant).map((key) => [
      key,
      `${who} and can't have ${WARNED[key].what}. ${WARNED[key].undo}, or untick the Grant on ${where}.`,
    ]),
  )
}

/** Why an MCP server can't be called `name`, beside those there are, or null where it can. */
export function mcpServerNameProblem(name: string, taken: string[]): string | null {
  if (!/^[A-Za-z][A-Za-z0-9_-]*$/.test(name)) {
    return "An MCP server's name begins with a letter and holds only letters, digits, `_` and `-`."
  }
  return taken.includes(name) ? `There is already an MCP server \`${name}\`.` : null
}

/** Define an MCP server whose command is yet to be written. */
export const addMcpServer = (name: string): Edit => ({
  op: 'set',
  path: ['mcp_servers', name],
  value: { command: [''] },
})

/** Give an MCP server another name. The Steps that name it are left as they are. */
export const renameMcpServer = (name: string, to: string): Edit => ({
  op: 'rename',
  path: ['mcp_servers', name],
  to,
})

/** Remove one of `count` MCP servers, `mcp_servers` going with the last. */
export const removeMcpServer = (name: string, count: number): Edit =>
  removeItem(['mcp_servers'], name, count, true)

/** Add a variable, to be given its value, to a mapping such as a Grant's `caches`. */
export const addVariable = (at: Path, key: string): Edit => ({
  op: 'set',
  path: [...at, key],
  value: '',
})

/** Write a timeout as typed, or give null where that is no number yet. */
export function minutesEdit(path: Path, written: string): Edit | null {
  const value = typedNumber(written)
  if (value === undefined) return null
  return value === null ? { op: 'remove', path } : { op: 'set', path, value }
}
