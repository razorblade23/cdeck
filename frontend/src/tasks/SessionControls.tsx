import { useState, type ReactNode } from 'react'
import { useAgentName, useAgents } from '../agents/api'
import { agentOf, conversationLabel, defaultAgent, installedAgents } from '../agents/agents'
import { TerminalLink } from '../terminal/TerminalLink'
import {
  launchOutput,
  sessionOffer,
  useStopSession,
  type OpenSessionRequest,
  type Task,
} from './api'
import { CopyableText } from './CopyableText'
import { Icon } from '../icons'
import { IconButton } from '../IconButton'
import { ModelPicker } from './ModelPicker'
import { SessionStateMarker } from './SessionStateMarker'

/** What a Card, panel or Column needs to offer Start, Resume and New session. */
export type Opening = {
  /** The Start or Resume under way, if any; no other can be asked for meanwhile. */
  pending: OpenSessionRequest | null
  /**
   * `model` is the one chosen for a Start, null for Default, and `agent` the key of the Agent
   * chosen, null for the default Agent; a Resume takes neither.
   */
  onOpenSession: (
    task: Pick<Task, 'id' | 'project_id'> & Partial<Pick<Task, 'number' | 'title' | 'blocked_by' | 'claim'>>,
    resume: boolean,
    model?: string | null,
    agent?: string | null,
  ) => void
  /**
   * A New session in the Project: a Local Task made for a Session sent no prompt, with `model` and
   * `agent` as for a Start.
   */
  onNewSession: (projectId: number, model?: string | null, agent?: string | null) => void
}

/**
 * A Task's Session, on its Card and in its panel: its Session state with the link to its
 * Terminal, the command that joins it and Stop, or else Start, or Resume and Start fresh for a Task
 * with a previous conversation, with a model picker for Start and Start fresh but not Resume. A
 * Task in Done offers neither of those. When the Sessions can't be
 * queried, they are still offered and the refusal says why. `onCard`, for the shorter Card, leaves
 * the command out and puts the link and Stop on one row. `inPanel`, for the Task panel, makes the
 * first control its one large button, with `beside`, such as **Move**, at the end of its row.
 */
export function SessionControls({
  task,
  opening,
  onCard,
  inPanel,
  beside,
}: {
  task: Task
  opening: Opening
  onCard?: boolean
  inPanel?: boolean
  /** With `inPanel`, more controls for the row. They show for a Task that offers no Session too. */
  beside?: ReactNode
}) {
  if (inPanel) return <PanelControls task={task} opening={opening} beside={beside} />
  if (task.has_session && onCard) {
    // Parts of the Card's action bar: its state first, then the two controls as icons.
    return (
      <>
        <span className="card-status">
          <SessionStateMarker session={task} />
        </span>
        <TerminalLink taskId={task.id} icon />
        <StopSession taskId={task.id} title={task.title} agent={task.agent} icon />
      </>
    )
  }
  if (task.has_session) {
    const link = <TerminalLink taskId={task.id} />
    const stop = <StopSession taskId={task.id} title={task.title} agent={task.agent} />
    return (
      <div style={{ fontSize: '0.85rem', display: 'grid', gap: 4 }}>
        <SessionStateMarker session={task} />
        {link}
        <AttachCommand session={task} />
        {stop}
      </div>
    )
  }
  const offer = sessionOffer(task)
  if (offer === null) return null
  return <OpenOffer task={task} offer={offer} opening={opening} onCard={onCard} />
}

/**
 * The Task panel's: one large button with the rest beside it, and on the line below the pickers or
 * the command that joins the Session. `beside` keeps its one place among them whatever is offered,
 * so that it isn't mounted anew, which would take the focus off **Move**.
 */
function PanelControls({
  task,
  opening,
  beside,
}: {
  task: Task
  opening: Opening
  beside?: ReactNode
}) {
  const offer = task.has_session ? null : sessionOffer(task)
  const { button, pickers, agents, reset } = useOpenOffer(task, opening, { inPanel: true })
  // Default again once nothing is offered, as on a Card, whose offer is unmounted then.
  if (offer === null) reset()
  return (
    <div className="panel-actions">
      {task.has_session ? (
        <>
          <span className="panel-actions-line">
            <SessionStateMarker session={task} />
          </span>
          <TerminalLink taskId={task.id} prominent />
          <StopSession taskId={task.id} title={task.title} agent={task.agent} withIcon />
        </>
      ) : offer === 'resume' ? (
        <>
          {button(true, 'Resume', 'Resuming…', 'primary')}
          {button(false, 'Start fresh', 'Starting…')}
        </>
      ) : (
        offer === 'start' && button(false, 'Start', 'Starting…', 'primary')
      )}
      {beside}
      {task.has_session ? (
        <div className="panel-actions-line">
          <AttachCommand session={task} />
        </div>
      ) : (
        offer !== null && (
          <div className="panel-actions-line panel-pickers">
            {offer === 'resume' && (
              <small data-testid="conversation-agent">
                {conversationLabel(agents, task.agent)}
              </small>
            )}
            {pickers}
          </div>
        )
      )}
    </div>
  )
}

/**
 * The parts of an offer to Start or Resume: its buttons and the pickers. The Agent and model chosen
 * are held here alone, so they are the defaults again after a `reset`, once what uses this has gone,
 * and after a reload.
 */
function useOpenOffer(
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
  const underWay = pending?.taskId === task.id ? pending : null

  function button(resume: boolean, label: string, busyLabel: string, variant?: 'primary') {
    return (
      <button
        type="button"
        data-variant={variant}
        className={inPanel && variant ? 'panel-primary' : undefined}
        disabled={pending !== null}
        onClick={() =>
          onOpenSession(task, resume, resume ? null : model, resume ? null : agent)
        }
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

  return { button, pickers, agents, chosen, model, agent, underWay, reset }
}

/**
 * Start, or Resume and Start fresh, with the model picker, whose choice goes once the Session has
 * opened and this has gone.
 */
function OpenOffer({
  task,
  offer,
  opening,
  onCard,
}: {
  task: Task
  offer: 'resume' | 'start'
  opening: Opening
  /** As parts of the Card's action bar: icons, with the pickers behind a chevron. */
  onCard?: boolean
}) {
  const { button, pickers, agents, chosen, model, agent, underWay } = useOpenOffer(task, opening)
  const { pending, onOpenSession } = opening

  if (onCard) {
    return (
      <CardOpenOffer
        task={task}
        offer={offer}
        busy={underWay ? (underWay.resume ? 'resume' : 'start') : null}
        disabled={pending !== null}
        conversation={offer === 'resume' ? conversationLabel(agents, task.agent) : null}
        choice={[agent && chosen?.display_name, model].filter(Boolean).join(' · ') || null}
        onOpen={(resume) =>
          onOpenSession(task, resume, resume ? null : model, resume ? null : agent)
        }
        pickers={pickers}
      />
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
      {pickers}
    </div>
  )
}

/**
 * The Card's Start, or Resume and Start fresh, as icons, and a chevron that shows the Agent and
 * model pickers under the bar. The chevron is marked while a choice other than the default stands.
 */
function CardOpenOffer(props: {
  task: Task
  offer: 'resume' | 'start'
  busy: 'resume' | 'start' | null
  disabled: boolean
  /** Whose conversation a Resume carries on. */
  conversation: string | null
  /** The Agent and model chosen, if not the defaults. */
  choice: string | null
  onOpen: (resume: boolean) => void
  pickers: ReactNode
}) {
  const [choosing, setChoosing] = useState(false)
  const startLabel = props.offer === 'resume' ? 'Start fresh' : 'Start'
  return (
    <>
      {props.offer === 'resume' && (
        <IconButton
          icon="resume"
          variant="primary"
          label={props.busy === 'resume' ? 'Resuming…' : 'Resume'}
          detail={props.conversation && `Carries on the ${props.conversation}`}
          disabled={props.disabled}
          onClick={() => props.onOpen(true)}
        />
      )}
      <IconButton
        icon="play"
        variant={props.offer === 'start' ? 'primary' : undefined}
        label={props.busy === 'start' ? 'Starting…' : startLabel}
        detail={props.choice ? `With ${props.choice}` : null}
        disabled={props.disabled}
        onClick={() => props.onOpen(false)}
      />
      <IconButton
        icon="chevronDown"
        label="Agent and model"
        detail={props.choice ?? 'Defaults'}
        marked={props.choice !== null}
        expanded={choosing}
        onClick={() => setChoosing(!choosing)}
      />
      {choosing && <div className="card-expand card-pickers">{props.pickers}</div>}
    </>
  )
}

/** Which installed Agent to Start with, the default one first chosen. Nothing if only one is. */
export function AgentPicker({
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
    <div role="alert" className="session-error">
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
  // Start fresh leaves the Agent to the server, which runs the default one.
  const agent = defaultAgent(useAgents().data)
  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 4, marginTop: 4 }}>
      <button type="button" onClick={() => onStartFresh(model)}>
        Start fresh
      </button>
      <ModelPicker value={model} onChange={setModel} agent={agent?.key ?? ''} />
    </div>
  )
}

/** Stop, behind a confirmation. `onAnswered` is called once that has been answered either way. */
export function StopSession({
  taskId,
  title,
  agent: agentKey,
  onAnswered,
  icon,
  withIcon,
}: {
  taskId: number
  title: string
  /** The key of the Agent of the Session, if known; else the default Agent is named. */
  agent?: string
  onAnswered?: () => void
  /** As an icon, for the Card's action bar. */
  icon?: boolean
  /** In words, led by its icon, for the Task panel. */
  withIcon?: boolean
}) {
  const stop = useStopSession()
  const agent = useAgentName(agentKey)

  function confirmStop() {
    if (window.confirm(`Stop the Session of "${title}"? This ends ${agent}.`)) {
      stop.mutate(taskId)
    }
    onAnswered?.()
  }

  if (icon) {
    return (
      <>
        <IconButton
          icon="stop"
          variant="danger"
          label={stop.isPending ? 'Stopping…' : 'Stop'}
          disabled={stop.isPending}
          onClick={confirmStop}
        />
        {stop.error && (
          <p role="alert" className="card-expand">
            {stop.error.message}
          </p>
        )}
      </>
    )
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
        {withIcon && <Icon name="stop" />}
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
