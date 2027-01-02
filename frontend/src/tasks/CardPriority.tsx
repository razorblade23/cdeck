import type { CardTask } from './api'
import { cardPriority } from './priority'

/** The level set on a Task itself, on its Card. It never moves the Card (ADR-0087). */
export function CardPriority({ task }: { task: Pick<CardTask, 'own_priority'> }) {
  const words = cardPriority(task)
  return words === null ? null : <div className="card-part card-priority">{words}</div>
}
