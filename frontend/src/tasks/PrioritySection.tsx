import { useSetPriority, type Task } from './api'
import { FoldRow } from './Fold'
import { priorityChoices, priorityText, trackLine, type Priority } from './priority'

/**
 * The Task panel's Priority, as a row that folds: the row says the level in force and where it
 * comes from, and holds the choices. It can be set whatever the Task's Runs are doing.
 */
export function PrioritySection({ task }: { task: Task }) {
  const set = useSetPriority(task.id)
  const track = trackLine(task)

  function choose(value: Priority | null) {
    // The buttons stay enabled while it saves, as a disabled one would drop the keyboard's focus.
    if (!set.isPending && value !== task.own_priority) set.mutate(value)
  }

  return (
    <FoldRow
      label="Priority"
      icon="priority"
      name="Priority"
      summary={priorityText(task)}
      always={set.error && <small role="alert">{set.error.message}</small>}
    >
      {track && <div className="muted">{track}</div>}
      <div role="group" aria-label="Priority of this Task" className="priority-choices">
        {priorityChoices(task).map((choice) => (
          <button
            key={choice.value ?? 'none'}
            type="button"
            aria-pressed={choice.chosen}
            aria-disabled={set.isPending || undefined}
            onClick={() => choose(choice.value)}
          >
            {set.isPending && set.variables === choice.value ? 'Saving…' : choice.label}
          </button>
        ))}
      </div>
    </FoldRow>
  )
}
