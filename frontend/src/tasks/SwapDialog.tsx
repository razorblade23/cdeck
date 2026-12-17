import { useState } from 'react'
import { useDialogProps } from '../dialogProps'
import { useBackToClose } from '../navigation'
import type { NowTask, SwapDestination } from './api'

type Props = {
  nowTasks: NowTask[]
  onConfirm: (swap: { swap_out_task_id: number; swap_destination: SwapDestination }) => void
  onCancel: () => void
}

/** Now is full: pick which Now Task leaves, and where it goes (its Project's Next by default). */
export function SwapDialog({ nowTasks, onConfirm, onCancel }: Props) {
  const [outId, setOutId] = useState<number | null>(nowTasks[0]?.id ?? null)
  const [destination, setDestination] = useState<SwapDestination>('next')
  const dialogProps = useDialogProps()
  useBackToClose(onCancel)

  return (
    <dialog open aria-label="Swap" {...dialogProps}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (outId !== null) onConfirm({ swap_out_task_id: outId, swap_destination: destination })
        }}
        style={{ display: 'grid', gap: 8 }}
      >
        <h2 style={{ margin: 0, fontSize: '1.1rem' }}>Now is full. Swap one out?</h2>
        {nowTasks.map((task) => (
          <label key={task.id}>
            <input
              type="radio"
              name="swap-out"
              checked={outId === task.id}
              onChange={() => setOutId(task.id)}
            />{' '}
            {task.title} <small>({task.project_name})</small>
          </label>
        ))}
        <label>
          Send it to{' '}
          <select
            value={destination}
            onChange={(e) => setDestination(e.target.value as SwapDestination)}
          >
            <option value="next">Next (top)</option>
            <option value="later">Later (top)</option>
            <option value="done">Done</option>
          </select>
        </label>
        <div style={{ display: 'flex', gap: 6 }}>
          <button type="submit" data-variant="primary" disabled={outId === null}>
            Swap
          </button>
          {/* The dialog takes the keyboard's focus. It can open while Enter is pressed or typing goes
              on, so the focus is on the choice that does nothing: a second Enter or a space confirms nothing. */}
          <button type="button" autoFocus onClick={onCancel}>
            Cancel
          </button>
        </div>
      </form>
    </dialog>
  )
}
