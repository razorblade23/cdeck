import type { BackendWrite } from './api'

export const DEFAULT_CONTEXT_SIZE = 16384

/** What a Backend's form holds, as typed. */
export type BackendFields = { name: string; address: string; model: string; contextSize: string }

export const EMPTY_BACKEND: BackendFields = {
  name: '',
  address: 'http://localhost:11434',
  model: '',
  contextSize: String(DEFAULT_CONTEXT_SIZE),
}

/** Whether any field was changed since the form opened with `opened`. */
export const isBackendChanged = (fields: BackendFields, opened: BackendFields): boolean =>
  (Object.keys(opened) as (keyof BackendFields)[]).some((key) => fields[key] !== opened[key])

/**
 * The body to send for what was typed, or why it can't be sent. A blank context size means the
 * default; the server judges the rest.
 */
export function backendBody(fields: BackendFields): BackendWrite | string {
  const size = fields.contextSize.trim()
  const contextSize = size === '' ? DEFAULT_CONTEXT_SIZE : Number(size)
  if (!Number.isInteger(contextSize) || contextSize < 1) {
    return 'The context size must be a whole number, 1 or more.'
  }
  return {
    name: fields.name.trim(),
    address: fields.address.trim(),
    model: fields.model.trim(),
    context_size: contextSize,
  }
}
