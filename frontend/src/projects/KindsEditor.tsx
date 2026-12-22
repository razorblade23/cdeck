import { Icon } from '../icons'
import { Panel } from '../page'
import { NamedRows } from './NamedRows'
import { addKind, editKind, moveKind, removeKind, type KindDraft } from './kinds'

/**
 * The Kinds of Edit project: what sorts of work this Project has, an ordered list of a name and a
 * description each. Triage picks one and a Track may name them. `technical` and `human` are built
 * in: first, and only their descriptions can change. The list is saved whole with the form; the
 * backend refuses a name it can't take, or a Kind that a Task or a Track uses, with the reason.
 */
export function KindsEditor(props: {
  kinds: KindDraft[]
  onChange: (kinds: KindDraft[]) => void
  /** A refusal about the Kind of this key, shown under it. */
  refused?: { key: number; message: string } | null
}) {
  const { kinds, onChange } = props
  return (
    <Panel
      id="project-kinds"
      icon="target"
      title="Kinds"
      description={
        <>
          What kind of work a Task is, such as <code>technical</code> or <code>design</code>. Triage
          chooses one for each Task by its description, and a Track may route by it. Only this
          Project has them.
        </>
      }
    >
      <NamedRows
        noun="Kind"
        drafts={kinds}
        onEdit={(key, change) => onChange(editKind(kinds, key, change))}
        onMove={(key, by) => onChange(moveKind(kinds, key, by))}
        onRemove={(key) => onChange(removeKind(kinds, key))}
        refused={props.refused}
      />
      <button type="button" className="panel-add" onClick={() => onChange(addKind(kinds))}>
        <Icon name="plus" />
        Add a Kind
      </button>
    </Panel>
  )
}
