import {
  useEffect,
  useEffectEvent,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from 'react'
import {
  useArchivedProjects,
  useCreateProject,
  useProjects,
  useSetArchived,
  useUpdateProject,
  type Project,
} from './projects/api'
import {
  BOARD_PATH,
  DESK_PATH,
  FOCUS_PATH,
  WORKFLOWS_PATH,
  navigate,
  useCurrentPath,
} from './navigation'
import { ApiError } from './api/client'
import { projectColourStyle } from './projects/colour'
import { pickProject, readLastProjectId, rememberProject } from './projects/lastProject'
import { ProjectForm } from './projects/ProjectForm'
import { ProjectSwitcher } from './projects/ProjectSwitcher'
import { afterSave } from './projects/tracksEditor'
import { Board, type BoardHandle } from './tasks/Board'
import { SyncNow } from './tasks/SyncNow'
import { LabelFilter } from './tasks/LabelFilter'
import { BoardViewSwitch } from './tasks/BoardViewSwitch'
import { setBoardChoice, useBoardChoice } from './tasks/boardChoices'
import { IdeaBadge } from './ideas/IdeaBadge'
import { Inbox } from './ideas/Inbox'
import { QuickCapture } from './ideas/QuickCapture'
import { useShortcut } from './shortcuts'
import { mayLeave } from './leaveGuard'
import { usePanes, useNarrowScreen } from './layout'
import { AppHeader } from './AppHeader'
import { BottomTabs } from './BottomTabs'
import { openPlace, type Place, type Screen } from './navPlace'
import { Settings } from './settings/Settings'
import { Page, PageHead } from './page'
import { closeProjectTrackPicks, useProjectTrackPicksTarget } from './workflows/overlays'
import { Desk } from './desk/Desk'
import { EvidencePane, RunPane } from './workflows/RunPage'
import { onTaskOpening } from './tasks/taskOpening'
import { BackupBanner } from './backups/BackupBanner'
import { WorkflowsPage } from './workflowsPage/WorkflowsPage'

/**
 * The Desk, the Board and the Workflows page, by the address, and what opens over them without one.
 * It stays mounted while you go between them, and holds what they share: the header and its light,
 * and the Project shown.
 */
export default function App() {
  const projects = useProjects()
  const [lastId, setLastId] = useState<number | null>(readLastProjectId)
  const narrow = useNarrowScreen()
  const panes = usePanes()
  const path = useCurrentPath()
  // What is open over the page at `path`, which a change of address always closes.
  const [opened, setOpened] = useState<{ screen: Screen; path: string } | null>(null)
  if (opened && opened.path !== path) setOpened(null)
  // The Task the next Board mounted is to open with.
  const [openTaskId, setOpenTaskId] = useState<number | null>(null)
  // The Board, while it is on screen.
  const board = useRef<BoardHandle>(null)

  const list = projects.data ?? []
  // Fall back to the first Project when the remembered one is gone (or never set).
  const current = pickProject(list, lastId)
  const choice = useBoardChoice(current?.id)
  const firstRun = projects.data !== undefined && list.length === 0

  // With no Project left there is none to add to or edit: the page offers to create the first.
  const needsProject = opened?.screen === 'newProject' || opened?.screen === 'editProject'
  const screen = opened && !(firstRun && needsProject) ? opened.screen : null
  const place = openPlace(path, screen, panes)

  useEffect(() => {
    if (current) rememberProject(current.id)
  }, [current])

  // A Run page's header may ask for a Project's Track picks, which are in its edit form.
  const picksTarget = useProjectTrackPicksTarget()
  const [picksTaken, setPicksTaken] = useState<number | null>(null)
  if (picksTarget !== picksTaken) {
    setPicksTaken(picksTarget)
    if (picksTarget !== null) {
      setLastId(picksTarget)
      setOpened({ screen: 'editProject', path: BOARD_PATH })
    }
  }
  useEffect(closeProjectTrackPicks, [picksTarget])

  const [capturing, setCapturing] = useState(false)

  // `i` opens quick capture from anywhere, except while typing in an input.
  useShortcut('i', () => setCapturing(true))

  // `f` enters the Focus view from the board, except while typing in an input. Not from the
  // other screens here, whose drafts it would throw away.
  useShortcut('f', () => navigate(FOCUS_PATH), place === 'board' && !capturing)

  const closeScreen = () => setOpened(null)

  /** Go to the Desk, the Board or the Workflows page, from whichever screen is open. */
  function go(to: string) {
    if (to === BOARD_PATH) board.current?.closePage()
    if (navigate(to)) closeScreen()
  }

  /**
   * Leave what is on screen for something else at the address `to`. Returns whether to go on: you
   * are asked once about unsaved changes, and not again where the address has already changed.
   */
  function leaveFor(to: string): boolean {
    if (window.location.pathname !== to) return navigate(to)
    return path !== to || mayLeave()
  }

  /**
   * Show one of the screens with no address, which takes the Board and what it holds off the page.
   * Over the Workflows page it opens at the Board's address, so that back returns to Workflows.
   */
  function show(other: Screen) {
    const at = place === 'workflows' ? BOARD_PATH : path
    if (leaveFor(at)) setOpened({ screen: other, path: at })
  }

  function open(to: Place) {
    if (to === 'desk') go(DESK_PATH)
    else if (to === 'board') go(BOARD_PATH)
    else if (to === 'workflows') go(WORKFLOWS_PATH)
    else show(to)
  }

  /** Go to a Project's Board, unless you choose to stay. Returns whether it went. */
  function select(id: number): boolean {
    if (!leaveFor(BOARD_PATH)) return false
    setLastId(id)
    closeScreen()
    setOpenTaskId(null)
    return true
  }

  /** Open a Task, going to its Project's board if that is not the one on screen. */
  function openTaskIn(projectId: number, taskId: number) {
    if (board.current && current?.id === projectId) board.current.openTask(taskId)
    else if (select(projectId)) setOpenTaskId(taskId)
  }

  // A Task asked for from elsewhere, such as a `T-42` in markdown.
  const openAsked = useEffectEvent(openTaskIn)
  useEffect(
    () => onTaskOpening((request) => openAsked(request.projectId, request.taskId)),
    [],
  )

  let body: ReactNode
  if (projects.isPending) body = 'Loading…'
  // A failed refetch, as while cdeck restarts, keeps what was last loaded, and any open drafts.
  else if (!projects.data) body = <p role="alert">Backend unreachable.</p>
  // Ideas work with no Projects at all, so the Inbox is reachable on first run too.
  else if (screen === 'inbox') body = <Inbox projects={list} />
  // Global skills need no Project, so it is reachable on first run too.
  else if (screen === 'settings') body = <Settings projects={list} onClose={closeScreen} />
  else if (screen === 'archivedProjects') body = <ArchivedProjects onClose={closeScreen} />
  else if (firstRun) {
    body = (
      <CreateProject
        heading="Create your first Project"
        onDone={(p) => select(p.id)}
        onCancel={undefined}
      />
    )
  } else if (screen === 'newProject') {
    body = (
      <CreateProject
        heading="New Project"
        onDone={(p) => select(p.id)}
        onCancel={closeScreen}
      />
    )
  } else if (screen === 'editProject' && current) {
    body = <EditProject key={current.id} project={current} onDone={closeScreen} />
  } else if (place !== 'board') {
    body =
      panes === 1 ? (
        <Desk projects={list} />
      ) : (
        <div className="desk-panes" data-panes={panes}>
          <div className="desk-pane">
            <Desk projects={list} />
          </div>
          <div className="run-pane">
            <RunPane />
          </div>
          {panes === 3 && <EvidencePane />}
        </div>
      )
  } else if (current) {
    body = (
      <>
        <div className="board-head">
          <h1>
            {current.name} <IdeaBadge projectId={current.id} onOpen={() => show('inbox')} />
          </h1>
          <div className="board-actions">
            <BoardViewSwitch
              projectId={current.id}
              filtering={choice.labels.length > 0}
              view={choice.view}
              onChange={(view) => setBoardChoice(current.id, { view })}
            />
            <LabelFilter
              projectId={current.id}
              chosen={choice.labels}
              onChange={(labels) => setBoardChoice(current.id, { labels })}
            />
            {current.github_repo && <SyncNow key={`sync-${current.id}`} projectId={current.id} />}
            <ArchiveButton key={`archive-${current.id}`} project={current} />
          </div>
        </div>
        <Board
          key={current.id}
          ref={board}
          projectId={current.id}
          initialOpenTaskId={openTaskId}
          onInitialOpened={() => setOpenTaskId(null)}
          onOpenInProject={openTaskIn}
          view={choice.view}
          labelFilter={choice.labels}
          onClearLabelFilter={() => setBoardChoice(current.id, { labels: [] })}
        />
      </>
    )
  }

  const onWorkflows = place === 'workflows'

  return (
    <>
      {/* The phone layout's Workflows page has a header of its own. */}
      {!(narrow && onWorkflows) && (
        <AppHeader
          place={place}
          hasProjects={list.length > 0}
          switcher={
            !onWorkflows &&
            current && <ProjectSwitcher projects={list} current={current} onSelect={select} />
          }
          onOpen={open}
          onFocusView={() => navigate(FOCUS_PATH)}
          onCapture={() => setCapturing(true)}
        />
      )}
      {capturing && projects.data && (
        <QuickCapture
          projects={list}
          defaultProjectId={current?.id ?? null}
          onClose={() => setCapturing(false)}
        />
      )}
      {onWorkflows ? (
        // In the same place in both layouts, so that a resize keeps an unsaved Workflow.
        <WorkflowsPage projects={projects} current={current} onSelectProject={setLastId} />
      ) : (
        <main
          // In the phone layout long names and messages wrap rather than widen the page.
          style={narrow ? { padding: '0.75rem', overflowWrap: 'anywhere' } : { padding: '2rem' }}
          className={narrow ? 'has-bottom-tabs' : undefined}
        >
          <BackupBanner />
          {body}
        </main>
      )}
      <BottomTabs place={place} onSelect={go} />
    </>
  )
}

function ArchiveButton({ project }: { project: Project }) {
  const archive = useSetArchived(project.id)
  return (
    <>
      <button
        data-variant="danger"
        disabled={archive.isPending}
        onClick={() => archive.mutate(true)}
      >
        Archive project
      </button>
      {archive.error && <p role="alert">{archive.error.message}</p>}
    </>
  )
}

function ArchivedProjects({ onClose }: { onClose: () => void }) {
  const archived = useArchivedProjects()
  return (
    <>
      <h1>Archived projects</h1>
      <button onClick={onClose}>Back to board</button>
      {archived.isPending ? (
        <p>Loading…</p>
      ) : archived.data?.length === 0 ? (
        <p>No archived Projects.</p>
      ) : (
        <ul>
          {archived.data?.map((p) => (
            <ArchivedRow key={p.id} project={p} />
          ))}
        </ul>
      )}
    </>
  )
}

function ArchivedRow({ project }: { project: Project }) {
  const unarchive = useSetArchived(project.id)
  return (
    <li style={{ overflowWrap: 'anywhere' }}>
      {project.name}{' '}
      <button disabled={unarchive.isPending} onClick={() => unarchive.mutate(false)}>
        Unarchive
      </button>
    </li>
  )
}

function CreateProject(props: {
  heading: string
  onDone: (project: Project) => void
  onCancel: (() => void) | undefined
}) {
  const create = useCreateProject()
  return (
    <Page>
      <PageHead
        title={props.heading}
        back={props.onCancel && { label: 'Back to board', onClick: props.onCancel }}
      />
      <ProjectForm
        submitLabel="Create"
        pending={create.isPending}
        error={create.error?.message ?? null}
        onSubmit={(values) => create.mutate(values, { onSuccess: props.onDone })}
        onCancel={props.onCancel}
      />
    </Page>
  )
}

function EditProject({ project, onDone }: { project: Project; onDone: () => void }) {
  const update = useUpdateProject(project.id)
  // Set when a save went through but left a Track that can never match: the page stays open.
  const [keptOpen, setKeptOpen] = useState(false)
  return (
    <Page>
      <PageHead
        title={
          <>
            Edit{' '}
            <span className="page-project" style={projectColourStyle(project) as CSSProperties}>
              {project.name}
            </span>
          </>
        }
        back={{ label: 'Back to board', onClick: onDone }}
      />
      <ProjectForm
        project={project}
        submitLabel="Save"
        pending={update.isPending}
        error={update.error?.message ?? null}
        errorData={update.error instanceof ApiError ? update.error.data : undefined}
        notice={
          keptOpen && !update.isPending && !update.error
            ? 'Saved, but some Tracks can never match. See the warning under Tracks.'
            : null
        }
        onSubmit={(values) => {
          setKeptOpen(false)
          update.mutate(values, {
            onSuccess: (saved) => (afterSave(saved) === 'close' ? onDone() : setKeptOpen(true)),
          })
        }}
        onCancel={onDone}
      />
    </Page>
  )
}
