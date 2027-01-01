import { useEffect, useState } from 'react'
import { apiPost } from '../api/client'
import { type IntakeView, onEachOpening } from './readAhead'

/** Ask cdeck to read ahead for the Project each time its Board opens Intake. */
export function useReadAhead(projectId: number, { hasIntake, narrow, tab, unfolded }: IntakeView) {
  const [seen] = useState(() =>
    onEachOpening(() => {
      // Nothing is shown of it, a failure included: opening a Task then reads GitHub itself.
      apiPost(`/projects/${projectId}/intake/read-ahead`, undefined).catch(() => {})
    }),
  )
  useEffect(() => {
    seen({ hasIntake, narrow, tab, unfolded })
  }, [seen, hasIntake, narrow, tab, unfolded])
}
