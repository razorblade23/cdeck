/** Minimal fetch wrapper for the FastAPI backend. Types come from `npm run gen:api`. */

/** A non-2xx response. `reason` and `message` come from the backend's domain errors when present. */
export class ApiError extends Error {
  status: number
  reason?: string
  /** The full JSON error body, e.g. the Now Tasks of a WIP refusal. */
  data?: Record<string, unknown>

  constructor(status: number, message: string, reason?: string, data?: Record<string, unknown>) {
    super(message)
    this.status = status
    this.reason = reason
    this.data = data
  }
}

/** `body` is sent as JSON, except a file, which is sent as it is. */
async function request<T>(
  method: string,
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  // A doubled prefix is a mistake in the caller, not a missing route, so fail loudly.
  if (path === '/api' || path.startsWith('/api/')) {
    throw new Error(`${method} ${path}: pass paths relative to /api; the client adds the prefix`)
  }
  const file = body instanceof Blob
  const type = file ? body.type || 'application/octet-stream' : 'application/json'
  const response = await fetch(`/api${path}`, {
    method,
    headers: body === undefined ? undefined : { 'Content-Type': type },
    body: body === undefined ? undefined : file ? body : JSON.stringify(body),
    signal,
  })
  if (!response.ok) {
    let message = `${method} /api${path} failed: ${response.status}`
    let reason: string | undefined
    let errorData: Record<string, unknown> | undefined
    try {
      const data = await response.json()
      if (typeof data.message === 'string') message = data.message
      if (typeof data.reason === 'string') reason = data.reason
      errorData = data
    } catch {
      // non-JSON error body; keep the generic message
    }
    throw new ApiError(response.status, message, reason, errorData)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export const apiGet = <T>(path: string) => request<T>('GET', path)
export const apiPost = <T>(path: string, body: unknown, signal?: AbortSignal) =>
  request<T>('POST', path, body, signal)
export const apiPut = <T>(path: string, body: unknown) => request<T>('PUT', path, body)
export const apiPatch = <T>(path: string, body: unknown) => request<T>('PATCH', path, body)
export const apiUpload = (path: string, file: Blob, signal: AbortSignal) =>
  request<void>('POST', path, file, signal)
/** `T` for a DELETE that answers with something. */
export const apiDelete = <T = void>(path: string, body?: unknown) =>
  request<T>('DELETE', path, body)
