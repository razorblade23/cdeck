import { useId, type ReactNode } from 'react'
import { conversationLabel } from '../agents/agents'
import { Icon } from '../icons'
import { IconButton } from '../IconButton'
import { TerminalLink } from '../terminal/TerminalLink'
import { CardRunLine } from '../workflows/CardRunLine'
import { RunChildrenButton } from '../workflows/RunChildrenButton'
import { useOffersWorkflows } from '../workflows/useOffersWorkflows'
import { runLineTakesOffer } from '../workflows/workflowButton'
import { TrackRunButton, WorkflowChoices } from '../workflows/WorkflowMenu'
import { sessionOffer, type Task } from './api'
import { noDrag } from './cardDrag'
import { CardMenu } from './CardMenu'
import { startChoiceLine } from './modelChoices'
import { MoveMenu, type Moving } from './MoveButton'
import { StopSession, type Opening } from './SessionControls'
import { SessionStateMarker } from './SessionStateMarker'
import { TrackControl } from './TrackControl'
import { useOpenOffer } from './useOpenOffer'

type Offer = 'resume' | 'start' | null

/**
 * The Card's row of controls, icons that name themselves in a tooltip: its Session or its Run's line
 * first, then Run, Run children, the Track and the Pull request, which wrap, and at the right end of
 * the last line the menu of other ways to start and **Move**, which never part. What a control opens
 * goes under the row at the Card's full width, as a part of the row itself (`card-expand`).
 */
export function CardActions({
  task,
  opening,
  moving,
}: {
  task: Task
  opening: Opening
  /** Given in the phone layout, for **Move**. */
  moving?: Moving
}) {
  const runInRow = runLineTakesOffer(task)
  const offer = runInRow || task.has_session ? null : sessionOffer(task)
  // Held here, as Start and the menu share the choice. Default again once nothing is offered.
  const start = useOpenOffer(task, opening)
  if (offer === null) start.reset()
  const workflows = useOffersWorkflows(task)
  const choice = offer && startChoiceLine(offer, start.choice)
  return (
    <div {...noDrag} className="card-part card-actions">
      {runInRow && (
        <CardRunLine
          taskId={task.id}
          projectId={task.project_id}
          suggestion={task.suggestion}
        />
      )}
      {task.has_session && (
        <>
          <span className="card-status">
            <SessionStateMarker session={task} />
          </span>
          <TerminalLink taskId={task.id} icon />
          <StopSession taskId={task.id} title={task.title} agent={task.agent} icon />
        </>
      )}
      {offer && <OpenButton task={task} offer={offer} start={start} />}
      {choice && <small className="card-expand card-choice">{choice}</small>}
      {workflows && <TrackRunButton task={task} />}
      <RunChildrenButton task={task} icon />
      <TrackControl task={task} offersRun={workflows} />
      {task.pull_request_url && (
        <IconButton
          icon="pullRequest"
          label="Pull request"
          href={task.pull_request_url}
          target="_blank"
        />
      )}
      {(offer || workflows || moving) && (
        <span className="card-actions-end">
          {(offer || workflows) && (
            <StartMenu task={task} offer={offer} start={start} workflows={workflows} />
          )}
          {moving && <MoveMenu task={task} moving={moving} />}
        </span>
      )}
    </div>
  )
}

/** Start or Resume, the Card's one filled button. */
function OpenButton({
  task,
  offer,
  start,
}: {
  task: Task
  offer: 'resume' | 'start'
  start: ReturnType<typeof useOpenOffer>
}) {
  if (offer === 'resume') {
    return (
      <IconButton
        icon="resume"
        variant="primary"
        // Start fresh is in the menu, which has closed by now, so the row says it is under way.
        label={start.underWay ? (start.underWay.resume ? 'Resuming…' : 'Starting…') : 'Resume'}
        detail={`Carries on the ${conversationLabel(start.agents, task.agent)}`}
        disabled={start.disabled}
        onClick={() => start.open(true)}
      />
    )
  }
  return (
    <IconButton
      icon="play"
      variant="primary"
      label={start.underWay ? 'Starting…' : 'Start'}
      detail={start.choice && `With ${start.choice}`}
      disabled={start.disabled}
      onClick={() => start.open(false)}
    />
  )
}

/** What the menu's button says it holds: the choice made, or else what there is to choose. */
function menuDetail(offer: Offer, choice: string | null, workflows: boolean): string {
  const line = offer && startChoiceLine(offer, choice)
  if (line) return line
  if (offer === null) return 'Another Workflow'
  const first = offer === 'resume' ? 'Start fresh' : 'Agent and model'
  return workflows ? `${first}, or another Workflow` : first
}

/** The choices rarely made, out of the row: what to start with, and the other Workflows. */
function StartMenu({
  task,
  offer,
  start,
  workflows,
}: {
  task: Task
  offer: Offer
  start: ReturnType<typeof useOpenOffer>
  workflows: boolean
}) {
  return (
    <CardMenu
      icon="more"
      label="More ways to start"
      detail={menuDetail(offer, start.choice, workflows)}
      marked={offer !== null && start.choice !== null}
      name="More ways to start"
      className="start-menu"
      unfolds
    >
      {(close) => (
        <>
          {offer && (
            <MenuPart heading={offer === 'resume' ? 'Start fresh with' : 'Start with'}>
              <div className="start-menu-pickers">
                {start.pickers}
                {offer === 'resume' && (
                  <button
                    type="button"
                    className="start-menu-fresh"
                    disabled={start.disabled}
                    onClick={() => {
                      close()
                      start.open(false)
                    }}
                  >
                    <Icon name="play" />
                    Start fresh
                  </button>
                )}
              </div>
            </MenuPart>
          )}
          {workflows && (
            <MenuPart heading="Run another Workflow">
              <WorkflowChoices task={task} disabled={start.disabled} onPick={close} />
            </MenuPart>
          )}
        </>
      )}
    </CardMenu>
  )
}

function MenuPart({ heading, children }: { heading: string; children: ReactNode }) {
  const id = useId()
  return (
    <div role="group" aria-labelledby={id} className="card-menu-part">
      <h3 id={id} className="card-menu-heading">
        {heading}
      </h3>
      {children}
    </div>
  )
}
