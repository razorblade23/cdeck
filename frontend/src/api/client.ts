/** Minimal fetch wrapper for the FastAPI backend. Types come from `npm run gen:api`. */
export async function apiGet<T>(path: string): Promise<T> {
  const response = await fetch(`/api${path}`)
  if (!response.ok) {
    throw new Error(`GET /api${path} failed: ${response.status}`)
  }
  return response.json() as Promise<T>
}
