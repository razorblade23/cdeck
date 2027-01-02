import { useState } from 'react'
import { useAgents } from '../agents/api'
import { agentOf } from '../agents/agents'
import { Icon } from '../icons'
import { AgentPicker, ModelPicker } from './ModelPicker'
import type { Opening } from './SessionControls'

/**
 * **New session** for a Project: a button that makes a Local Task in Now and opens a Session on it
 * sent no prompt, as if the Agent were run in a terminal. The Agent and model pickers are behind a
 * chevron and are Default until chosen. No Starter skill is asked about.
 */
export function NewSession({ projectId, opening }: { projectId: number; opening: Opening }) {
  const [model, setModel] = useState<string | null>(null)
  // The Agent chosen, null for the default one, which the server then runs.
  const [agent, setAgent] = useState<string | null>(null)
  const [choosing, setChoosing] = useState(false)
  const chosen = agentOf(useAgents().data, agent)
  const { pending } = opening
  const busy = pending?.taskId === null && pending.projectId === projectId
  return (
    <>
      <span className="new-session">
        <button
          type="button"
          className="new-session-button"
          disabled={pending !== null}
          onClick={() => opening.onNewSession(projectId, model, agent)}
        >
          {busy ? 'Opening…' : 'New session'}
        </button>
        <button
          type="button"
          className="column-add"
          aria-label="Agent and model for a New session"
          aria-expanded={choosing}
          onClick={() => setChoosing(!choosing)}
        >
          <Icon name="chevronDown" className="fold-chevron" />
        </button>
      </span>
      {choosing && (
        <div className="new-session-pickers">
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
        </div>
      )}
    </>
  )
}
