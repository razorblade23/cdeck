import { IconButton } from '../IconButton'
import { Icon } from '../icons'
import { Panel } from '../page'
import { RowRefusal } from './RowRefusal'
import { addArea, canMoveArea, editArea, moveArea, removeArea, type AreaDraft } from './areas'

/**
 * The Areas of Edit project: the parts of this repository that differ in how much care they need,
 * an ordered list of a name and a description each. Triage picks from them and a Track may name
 * them. The list is saved whole with the form; the backend refuses a name it can't take, or an
 * Area that a Task or a Track uses, with the reason.
 */
export function AreasEditor(props: {
  areas: AreaDraft[]
  onChange: (areas: AreaDraft[]) => void
  /** A refusal about the Area of this key, shown under it. */
  refused?: { key: number; message: string } | null
}) {
  const { areas, onChange } = props
  return (
    <Panel
      id="project-areas"
      icon="layers"
      title="Areas"
      description={
        <>
          Parts of this repository that need different care, such as <code>finance</code> or{' '}
          <code>docs</code>. Triage says which a Task touches, and a Track may route by them. Only
          this Project has them.
        </>
      }
    >
      {areas.length === 0 ? (
        <p className="panel-empty">No Areas. Add one to have Triage say where a Task touches.</p>
      ) : (
        <ul className="row-list">
          {areas.map((area, place) => (
            <li key={area.key} className="area-row">
              <div className="fields fields-2">
                <label className="field">
                  <span className="field-label">Name</span>
                  <input
                    className="field-data"
                    value={area.name}
                    onChange={(e) => onChange(editArea(areas, area.key, { name: e.target.value }))}
                    required
                  />
                </label>
                <label className="field">
                  <span className="field-label">Description</span>
                  <input
                    value={area.description}
                    onChange={(e) =>
                      onChange(
                        editArea(areas, area.key, {
                          description: e.target.value,
                        }),
                      )
                    }
                    required
                  />
                </label>
              </div>
              <div className="row-actions">
                <IconButton
                  icon="chevronUp"
                  label="Move up"
                  detail={canMoveArea(areas, area.key, -1) ? area.name : 'It is the first Area.'}
                  disabled={!canMoveArea(areas, area.key, -1)}
                  onClick={() => onChange(moveArea(areas, area.key, -1))}
                />
                <IconButton
                  icon="chevronDown"
                  label="Move down"
                  detail={canMoveArea(areas, area.key, 1) ? area.name : 'It is the last Area.'}
                  disabled={!canMoveArea(areas, area.key, 1)}
                  onClick={() => onChange(moveArea(areas, area.key, 1))}
                />
                <IconButton
                  icon="trash"
                  variant="danger"
                  label="Remove"
                  detail={area.name || `Area ${place + 1}`}
                  onClick={() => onChange(removeArea(areas, area.key))}
                />
              </div>
              {props.refused?.key === area.key && <RowRefusal message={props.refused.message} />}
            </li>
          ))}
        </ul>
      )}
      <button type="button" className="panel-add" onClick={() => onChange(addArea(areas))}>
        <Icon name="plus" />
        Add an Area
      </button>
    </Panel>
  )
}
