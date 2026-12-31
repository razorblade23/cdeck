import type { Task } from './api'

type ColumnName = Exclude<Task['column'], 'intake'>

/** The Columns of the board in the order they are listed, with the name each is shown by. */
export const COLUMNS: { name: ColumnName; label: string }[] = [
  { name: 'now', label: 'Now' },
  { name: 'next', label: 'Next' },
  { name: 'later', label: 'Later' },
  { name: 'done', label: 'Done' },
]

/** Just the names, for code that goes through every Column. */
export const COLUMN_NAMES: ColumnName[] = COLUMNS.map((c) => c.name)

/** The name a Column is shown by. */
export const COLUMN_LABELS = Object.fromEntries(COLUMNS.map((c) => [c.name, c.label])) as Record<
  ColumnName,
  string
>
