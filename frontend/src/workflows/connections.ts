import type { Reads } from './stepCard'
import type { UsedBy } from './usedBy'

/**
 * How a card relates to the open Step: its output is read by the open Step ("feeds"), or it reads
 * the open Step's output ("reads"). The word is on the card, so colour is not the only sign.
 */
export type Connection = 'feeds' | 'reads'

export const CONNECTION_LABELS: Record<Connection, string> = {
  feeds: 'Read by the open Step',
  reads: 'Reads the open Step',
}

/**
 * The connections of the open Step, by the id of the Step on the other end, from the latest check.
 * Nothing when no Step is open. A Step on both ends is "feeds" and "reads" both, in that order.
 */
export function connectionsOf(
  openId: string | null,
  reads: Reads,
  usedBy: UsedBy,
): Readonly<Record<string, Connection[]>> {
  const found: Record<string, Connection[]> = {}
  if (openId === null) return found
  const add = (id: string, connection: Connection) => {
    if (id === openId) return
    ;(found[id] ??= []).push(connection)
  }
  for (const id of reads[openId] ?? []) add(id, 'feeds')
  for (const id of usedBy[openId] ?? []) add(id, 'reads')
  return found
}
