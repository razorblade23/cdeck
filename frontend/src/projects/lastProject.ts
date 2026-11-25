/** The Project whose board was last shown, which the board opens on. */

const KEY = 'cdeck.lastProjectId'

export function readLastProjectId(): number | null {
  const raw = localStorage.getItem(KEY)
  return raw === null ? null : Number(raw)
}

export function rememberProject(id: number) {
  localStorage.setItem(KEY, String(id))
}
