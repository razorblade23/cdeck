/** Minimal fetch wrapper for the FastAPI backend. Types come from `npm run gen:api`. */

/** A non-2xx response. `reason` and `message` come from the backend's domain errors when present. */
export class ApiError extends Error {
  status: number
  reason?: string

  constructor(status: number, message: string, reason?: string) {
    super(message)
    this.status = status
    this.reason = reason
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(`/api${path}`, {
    method,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!response.ok) {
    let message = `${method} /api${path} failed: ${response.status}`
    let reason: string | undefined
    try {
      const data = await response.json()
      if (typeof data.message === 'string') message = data.message
      if (typeof data.reason === 'string') reason = data.reason
    } catch {
      // non-JSON error body; keep the generic message
    }
    throw new ApiError(response.status, message, reason)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export const apiGet = <T>(path: string) => request<T>('GET', path)
export const apiPost = <T>(path: string, body: unknown) => request<T>('POST', path, body)
export const apiPatch = <T>(path: string, body: unknown) => request<T>('PATCH', path, body)
export const apiDelete = (path: string) => request<void>('DELETE', path)
