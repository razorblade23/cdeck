import { useState } from 'react'
import { useAgents } from '../agents/api'
import { agentOf } from '../agents/agents'
import { Icon } from '../icons'
import { useModels, type Task } from './api'
import { startChoice } from './modelChoices'
import { AgentPicker, ModelPicker } from './ModelPicker'
import type { Opening } from './SessionControls'

/**
 * The parts of an offer to Start or Resume: its buttons and the pickers. The Agent and model chosen
 * are held here alone, so they are the defaults again after a `reset`, once what uses this has gone,
 * and after a reload.
 */
export function useOpenOffer(
  task: Task,
  opening: Opening,
  { inPanel = false }: { inPanel?: boolean } = {},
) {
  const [model, setModel] = useState<string | null>(null)
  // The Agent chosen, null for the default one, which Start then leaves to the server.
  const [agent, setAgent] = useState<string | null>(null)
  const { pending, onOpenSession } = opening
  const agents = useAgents().data
  const chosen = agentOf(agents, agent)
  // Read for the chosen model's label alone, as the pickers read them for themselves.
  const models = useModels(model !== null).data
  const choice = startChoice(agents, models, agent, model)
  const underWay = pending?.taskId === task.id ? pending : null

  function open(resume: boolean) {
    onOpenSession(task, resume, resume ? null : model, resume ? null : agent)
  }

  function button(resume: boolean, label: string, busyLabel: string, variant?: 'primary') {
    return (
      <button
        type="button"
        data-variant={variant}
        className={inPanel && variant ? 'panel-primary' : undefined}
        disabled={pending !== null}
        onClick={() => open(resume)}
        style={inPanel ? undefined : { fontSize: '0.85rem' }}
      >
        {inPanel && variant && <Icon name={resume ? 'resume' : 'play'} />}
        {underWay?.resume === resume ? busyLabel : label}
      </button>
    )
  }

  // For a Start, which a Resume is not: it runs the Agent it was started with.
  const pickers = (
    <>
      <AgentPicker
        value={chosen?.key ?? null}
        onChange={(key) => {
          setAgent(key)
          setModel(null)
        }}
        disabled={pending !== null}
      />
      <ModelPicker
        value={model}
        onChange={setModel}
        disabled={pending !== null}
        agent={chosen?.key ?? ''}
      />
    </>
  )

  function reset() {
    if (model !== null) setModel(null)
    if (agent !== null) setAgent(null)
  }

  return { button, pickers, agents, choice, underWay, disabled: pending !== null, open, reset }
}
