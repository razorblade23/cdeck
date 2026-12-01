// PROTOTYPE, throwaway (#212). Where the app mounts the chosen variant.
import { useEffect } from 'react'
import type { Task } from '../tasks/api'
import { useVariant } from './install'
import { clearPanelRequest, useStore } from './store'
import { CardA, PanelA } from './VariantA'
import { CardB, HeaderB, OverlayB, PanelB } from './VariantB'
import { CardC, HeaderC, OverlayC } from './VariantC'

export function RunCard({ task, onOpen }: { task: Task; onOpen: () => void }) {
  const variant = useVariant()
  if (variant === 'A') return <CardA task={task} onOpen={onOpen} />
  if (variant === 'B') return <CardB task={task} />
  return <CardC task={task} />
}

export function RunPanel({ task }: { task: Task }) {
  const variant = useVariant()
  if (variant === 'A') return <PanelA key={task.id} task={task} />
  if (variant === 'B') return <PanelB key={task.id} task={task} />
  return null // C works from the Card and its drawer
}

export function RunHeader() {
  const variant = useVariant()
  if (variant === 'B') return <HeaderB />
  if (variant === 'C') return <HeaderC />
  return null // A has only the Card marker
}

export function RunOverlay() {
  const variant = useVariant()
  if (variant === 'B') return <OverlayB />
  if (variant === 'C') return <OverlayC />
  return null
}

export function usePanelRequest(open: (projectId: number, taskId: number) => void) {
  const request = useStore().panelRequest
  useEffect(() => {
    if (!request) return
    open(request.projectId, request.taskId)
    clearPanelRequest()
  })
}
