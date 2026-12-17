import { IconButton } from '../IconButton'
import { Icon } from '../icons'
import type { Task } from '../tasks/api'
import { openRunChildren } from './overlays'
import { canRunChildren } from './runChildren'

/**
 * **Run children** on a Parent Task with open Child Tasks: opens the dialog that shows what
 * would be carried out. A button in the Task's panel, an icon in the Card's action bar.
 */
export function RunChildrenButton({ task, icon = false }: { task: Task; icon?: boolean }) {
  if (!canRunChildren(task)) return null
  const open = () => openRunChildren({ taskId: task.id, taskTitle: task.title })
  if (icon) {
    return (
      <IconButton
        icon="layers"
        label="Run children"
        detail="Carry out its ready-for-agent Child Tasks in the order their blockers set"
        onClick={open}
      />
    )
  }
  return (
    <button type="button" className="run-children-button" onClick={open}>
      <Icon name="layers" />
      Run children
    </button>
  )
}
