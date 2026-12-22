import { Icon } from '../icons'
import { Panel } from '../page'
import { NamedRows } from './NamedRows'
import { addArea, editArea, moveArea, removeArea, type AreaDraft } from './areas'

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
        <NamedRows
          noun="Area"
          drafts={areas}
          onEdit={(key, change) => onChange(editArea(areas, key, change))}
          onMove={(key, by) => onChange(moveArea(areas, key, by))}
          onRemove={(key) => onChange(removeArea(areas, key))}
          refused={props.refused}
        />
      )}
      <button type="button" className="panel-add" onClick={() => onChange(addArea(areas))}>
        <Icon name="plus" />
        Add an Area
      </button>
    </Panel>
  )
}
