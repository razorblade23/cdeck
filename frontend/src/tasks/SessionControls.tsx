import { useState } from 'react'
import { useAgentName, useAgents } from '../agents/api'
import { agentOf, conversationLabel, installedAgents } from '../agents/agents'
import { useModels } from './api'
import { TerminalLink } from '../terminal/TerminalLink'
import {
  launchOutput,
  sessionOffer,
  useStopSession,
  type OpenSessionRequest,
  type Task,
} from './api'
import { CopyableText } from './CopyableText'
import { ModelPicker } from './ModelPicker'
import { SessionStateMarker } from './SessionStateMarker'

/** What a Card or panel needs to offer Start and Resume. */
export type Opening = {
  /** The Start or Resume under way, if any; no other can be asked for meanwhile. */
  pending: OpenSessionRequest | null
  /**
   * `model` is the one chosen for a Start, null for Default, and `agent` the key of the Agent
   * chosen, null for the default Agent; a Resume takes neither.
   */
  onOpenSession: (
    task: Pick<Task, 'id' | 'project_id'>,
    resume: boolean,
    model?: string | null,
    agent?: string | null,
  ) => void
}

/**
 * A Task's Session, on its Card and in its panel: its Session state with the link to its
 * Terminal, the command that joins it and Stop, or else Start, or Resume and Start fresh for a Task
 * with a previous conversation, with a model picker for Start and Start fresh but not Resume. A
 * Task in Done offers neither of those. When the Sessions can't be
 * queried, they are still offered and the refusal says why. `onCard`, for the shorter Card, leaves
 * the command out and puts the link and Stop on one row.
 */
export function SessionControls({
  task,
  opening,
  onCard,
}: {
  task: Task
  opening: Opening
  onCard?: boolean
}) {
  if (task.has_session) {
    const link = <TerminalLink taskId={task.id} />
    const stop = <StopSession taskId={task.id} title={task.title} agent={task.agent} />
    return (
      <div style={{ fontSize: '0.85rem', display: 'grid', gap: 4 }}>
        <SessionStateMarker session={task} />
        {onCard ? (
          <div className="card-session-row">
            {link}
            {stop}
          </div>
        ) : (
          <>
            {link}
            <AttachCommand session={task} />
            {stop}
          </>
        )}
      </div>
    )
  }
  const offer = sessionOffer(task)
  if (offer === null) return null
  return <OpenOffer task={task} offer={offer} opening={opening} />
}

/**
 * Start, or Resume and Start fresh, with the model picker. The choice is held here alone, so it is
 * Default again once the Session has opened and this has gone, and after a reload.
 */
function OpenOffer({
  task,
  offer,
  opening,
}: {
  task: Task
  offer: 'resume' | 'start'
  opening: Opening
}) {
  const [model, setModel] = useState<string | null>(null)
  // The Agent chosen, null for the default one, which Start then leaves to the server.
  const [agent, setAgent] = useState<string | null>(null)
  const { pending, onOpenSession } = opening
  const models = useModels()
  const agents = useAgents().data
  const chosen = agentOf(agents, agent)
  // The models listed are those of the Agents that have them: Codex runs with its own.
  const hasModels =
    !models.data || !chosen || models.data.agents.some((listed) => listed.agent === chosen?.display_name)
  const underWay = pending?.taskId === task.id ? pending : null

  function button(resume: boolean, label: string, busyLabel: string, variant?: 'primary') {
    return (
      <button
        type="button"
        data-variant={variant}
        disabled={pending !== null}
        onClick={() =>
          onOpenSession(task, resume, resume ? null : model, resume ? null : agent)
        }
        style={{ fontSize: '0.85rem' }}
      >
        {underWay?.resume === resume ? busyLabel : label}
      </button>
    )
  }

  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 4 }}>
      {offer === 'resume' ? (
        <>
          {button(true, 'Resume', 'Resuming…', 'primary')}
          <small data-testid="conversation-agent">{conversationLabel(agents, task.agent)}</small>
          {button(false, 'Start fresh', 'Starting…')}
        </>
      ) : (
        button(false, 'Start', 'Starting…', 'primary')
      )}
      {/* For a Start, which a Resume is not: it runs the Agent it was started with. */}
      <AgentPicker
        value={chosen?.key ?? null}
        onChange={(key) => {
          setAgent(key)
          setModel(null)
        }}
        disabled={pending !== null}
      />
      {hasModels && <ModelPicker value={model} onChange={setModel} disabled={pending !== null} />}
    </div>
  )
}

/** Which installed Agent to Start with, the default one first chosen. Nothing if only one is. */
function AgentPicker({
  value,
  onChange,
  disabled,
}: {
  value: string | null
  onChange: (agent: string) => void
  disabled?: boolean
}) {
  const installed = installedAgents(useAgents().data)
  if (installed.length < 2) return null
  return (
    <label style={{ display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }}>
      Agent:
      <select
        value={value ?? ''}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
      >
        {installed.map((agent) => (
          <option key={agent.key} value={agent.key}>
            {agent.display_name}
          </option>
        ))}
      </select>
    </label>
  )
}

/** The command that joins a live Session from a terminal, or why there is none. */
export function AttachCommand({
  session,
}: {
  session: Pick<Task, 'attach_command' | 'attach_blocked'>
}) {
  if (session.attach_command) {
    return <CopyableText text={session.attach_command} copyLabel="Copy attach command" />
  }
  return session.attach_blocked && <small>{session.attach_blocked}</small>
}

/**
 * Why a Start or Resume was refused, with the Agent's own message if it exited as soon as it
 * started, and Start fresh with a model picker if `onStartFresh` offers it.
 */
export function SessionError({
  error,
  onStartFresh,
}: {
  error: Error
  onStartFresh?: (model: string | null) => void
}) {
  const output = launchOutput(error)
  return (
    <div role="alert" style={{ overflowWrap: 'anywhere', margin: '1em 0' }}>
      {error.message}
      {output && (
        <pre
          className="launch-output"
          style={{
            whiteSpace: 'pre-wrap',
            maxHeight: '15em',
            overflow: 'auto',
            padding: '0.5rem',
          }}
        >
          {output}
        </pre>
      )}
      {onStartFresh && <StartFresh onStartFresh={onStartFresh} />}
    </div>
  )
}

/** Start fresh beside a model picker of its own, whose choice goes when this does. */
function StartFresh({ onStartFresh }: { onStartFresh: (model: string | null) => void }) {
  const [model, setModel] = useState<string | null>(null)
  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 4, marginTop: 4 }}>
      <button type="button" onClick={() => onStartFresh(model)}>
        Start fresh
      </button>
      <ModelPicker value={model} onChange={setModel} />
    </div>
  )
}

/** Stop, behind a confirmation. `onAnswered` is called once that has been answered either way. */
export function StopSession({
  taskId,
  title,
  agent: agentKey,
  onAnswered,
}: {
  taskId: number
  title: string
  /** The key of the Agent of the Session, if known; else the default Agent is named. */
  agent?: string
  onAnswered?: () => void
}) {
  const stop = useStopSession()
  const agent = useAgentName(agentKey)

  function confirmStop() {
    if (window.confirm(`Stop the Session of "${title}"? This ends ${agent}.`)) {
      stop.mutate(taskId)
    }
    onAnswered?.()
  }

  return (
    <>
      <button
        type="button"
        data-variant="danger"
        disabled={stop.isPending}
        onClick={confirmStop}
        style={{ justifySelf: 'start' }}
      >
        {stop.isPending ? 'Stopping…' : 'Stop'}
      </button>
      {stop.error && (
        <p role="alert" style={{ overflowWrap: 'anywhere', margin: 0 }}>
          {stop.error.message}
        </p>
      )}
    </>
  )
}
