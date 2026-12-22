import { IconButton } from '../IconButton'
import { RowRefusal } from './RowRefusal'
import { canMoveEntry, type NamedDraft, type NamedEntry } from './namedDrafts'

/**
 * The rows of a Project's Kinds or Areas: a name and a description each, then Move up, Move down
 * and Remove. A built-in entry shows its name as text, and only its description can change.
 */
export function NamedRows(props: {
  /** What one entry is, as the buttons say it. */
  noun: 'Kind' | 'Area'
  drafts: NamedDraft[]
  onEdit: (key: number, change: Partial<NamedEntry>) => void
  onMove: (key: number, by: -1 | 1) => void
  onRemove: (key: number) => void
  /** A refusal about the entry of this key, shown under it. */
  refused?: { key: number; message: string } | null
}) {
  const { noun, drafts } = props
  const movable = drafts.some((entry) => entry.builtIn) ? `${noun} you can move` : noun
  return (
    <ul className="row-list">
      {drafts.map((entry, place) => {
        const up = canMoveEntry(drafts, entry.key, -1)
        const down = canMoveEntry(drafts, entry.key, 1)
        return (
          <li key={entry.key} className="named-row">
            {entry.builtIn && (
              <span className="named-row-head">
                <span className="setting-label">{entry.name}</span>
                <span className="field-optional">Built in</span>
              </span>
            )}
            <div className={entry.builtIn ? 'fields' : 'fields fields-2'}>
              {!entry.builtIn && (
                <label className="field">
                  <span className="field-label">Name</span>
                  <input
                    className="field-data"
                    value={entry.name}
                    onChange={(e) => props.onEdit(entry.key, { name: e.target.value })}
                    required
                  />
                </label>
              )}
              <label className="field">
                <span className="field-label">Description</span>
                <input
                  aria-label={entry.builtIn ? `Description of ${entry.name}` : undefined}
                  value={entry.description}
                  onChange={(e) => props.onEdit(entry.key, { description: e.target.value })}
                  required
                />
              </label>
            </div>
            {!entry.builtIn && (
              <div className="row-actions">
                <IconButton
                  icon="chevronUp"
                  label="Move up"
                  detail={up ? entry.name : `It is the first ${movable}.`}
                  disabled={!up}
                  onClick={() => props.onMove(entry.key, -1)}
                />
                <IconButton
                  icon="chevronDown"
                  label="Move down"
                  detail={down ? entry.name : `It is the last ${movable}.`}
                  disabled={!down}
                  onClick={() => props.onMove(entry.key, 1)}
                />
                <IconButton
                  icon="trash"
                  variant="danger"
                  label="Remove"
                  detail={entry.name || `${noun} ${place + 1}`}
                  onClick={() => props.onRemove(entry.key)}
                />
              </div>
            )}
            {props.refused?.key === entry.key && <RowRefusal message={props.refused.message} />}
          </li>
        )
      })}
    </ul>
  )
}
