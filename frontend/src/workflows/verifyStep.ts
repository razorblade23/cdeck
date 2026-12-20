/**
 * The Verify commands of an Agent step: what the file's text says of them, and the edits that
 * change them. Each edit changes just what it is about, so that `rounds`, `minutes`, `model` and
 * the comments stay.
 */

// The `.ts` extension lets node's test runner load this file.
import type { Edit, Path } from './yamlEdit.ts'
import { mapping, parseCore, textOr } from './yamlValues.ts'

/** The most commands a `verify:` block takes. */
export const MOST_COMMANDS = 10

export type VerifyCommand = { run: string; dir: string }

/** The Verify commands of the Step at `path`, none where it has no `verify:`. */
export function readVerify(text: string, path: Path): VerifyCommand[] {
  let node: unknown = mapping(parseCore(text).toJS({ maxAliasCount: -1 }))
  for (const key of path) node = (node as Record<string, unknown> | null | undefined)?.[String(key)]
  const commands = mapping(mapping(node).verify).commands
  return Array.isArray(commands)
    ? commands.map((command) => ({
        run: textOr(mapping(command).run) ?? '',
        dir: textOr(mapping(command).dir) ?? '',
      }))
    : []
}

const commandsPath = (path: Path): Path => [...path, 'verify', 'commands']

/** Add an empty command, making the `verify:` block where the Step has none. */
export function addVerifyCommand(text: string, path: Path): Edit {
  return readVerify(text, path).length === 0
    ? { op: 'set', path: [...path, 'verify'], value: { commands: [{ run: '' }] } }
    : { op: 'insert', path: commandsPath(path), value: { run: '' } }
}

/** Write what a command runs. It is required, so emptied it stays, empty. */
export const setVerifyRun = (path: Path, index: number, run: string): Edit => ({
  op: 'set',
  path: [...commandsPath(path), index, 'run'],
  value: run,
})

/** Write the folder a command runs in; emptied, the command runs in the Worktree's root. */
export const setVerifyDir = (path: Path, index: number, dir: string): Edit =>
  dir === ''
    ? { op: 'remove', path: [...commandsPath(path), index, 'dir'] }
    : { op: 'set', path: [...commandsPath(path), index, 'dir'], value: dir }

/** Take a command out. The block goes with its last, as it names no commands then. */
export function removeVerifyCommand(text: string, path: Path, index: number): Edit {
  return readVerify(text, path).length <= 1
    ? { op: 'remove', path: [...path, 'verify'] }
    : { op: 'remove', path: [...commandsPath(path), index] }
}

export type VerifySetting = 'rounds' | 'minutes' | 'model'

/** What the file says of the block's `rounds`, `minutes` and `model`, empty where it says nothing. */
export function readVerifySettings(text: string, path: Path): Record<VerifySetting, string> {
  let node: unknown = mapping(parseCore(text).toJS({ maxAliasCount: -1 }))
  for (const key of path) node = (node as Record<string, unknown> | null | undefined)?.[String(key)]
  const block = mapping(mapping(node).verify)
  return {
    rounds: textOr(block.rounds) ?? '',
    minutes: textOr(block.minutes) ?? '',
    model: textOr(block.model) ?? '',
  }
}

/** Write a setting of the block, or take it out where `value` is null. */
export const setVerifySetting = (path: Path, key: VerifySetting, value: number | string | null): Edit =>
  value === null || value === ''
    ? { op: 'remove', path: [...path, 'verify', key] }
    : { op: 'set', path: [...path, 'verify', key], value }
