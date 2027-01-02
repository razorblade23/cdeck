import {
  useEffect,
  useEffectEvent,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from 'react'
import { useQueryClient } from '@tanstack/react-query'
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
import { runIdOfPath } from './routes'
import { ApiError } from './api/client'
import { projectColourStyle } from './projects/colour'
import { editedProject } from './projects/editedProject'
import { pickProject, readLastProjectId, rememberProject } from './projects/lastProject'
import { ProjectForm, type ProjectFormValues } from './projects/ProjectForm'
import { ProjectSwitcher } from './projects/ProjectSwitcher'
import { savedOutcome, saveOpened, type ProjectDraft } from './projects/projectDraft'
import {
  discardProjectDraft,
  PROJECT_DRAFTS_KEY,
  useProjectDrafts,
} from './projects/projectDraftApi'
import { Board, type BoardHandle } from './tasks/Board'
import { openIntake } from './tasks/intakeOpen'
import { SyncNow } from './tasks/SyncNow'
import { LabelFilter } from './tasks/LabelFilter'
import { BoardViewSwitch } from './tasks/BoardViewSwitch'
import { setBoardChoice, useBoardChoice } from './tasks/boardChoices'
import { IdeaBadge } from './ideas/IdeaBadge'
import { Inbox } from './ideas/Inbox'
import { QuickCapture } from './ideas/QuickCapture'
import { useShortcut } from './shortcuts'
import { leaveUnasked, mayLeave } from './leaveGuard'
import { usePanes, useNarrowScreen } from './layout'
import { AppHeader } from './AppHeader'
import { BottomTabs } from './BottomTabs'
import { keepsFirstRunForm, openPlace, type Place, type Screen } from './navPlace'
import { panesForWidth } from './panes'
import { Settings } from './settings/Settings'
import { Callout, Page, PageHead } from './page'
import { useMounted } from './useMounted'
import {
  closeProjectDraft,
  takeProjectTrackPicks,
  useProjectDraftTarget,
  useProjectTrackPicksTarget,
} from './workflows/overlays'
import { Desk } from './desk/Desk'
import { EvidencePane, RunPane } from './workflows/RunPage'
import { onTaskOpening } from './tasks/taskOpening'
import { BackupBanner } from './backups/BackupBanner'
import { WorkflowsPage } from './workflowsPage/WorkflowsPage'

// Read as the address changes, as the window may have been resized since the form was opened.
const keepsFirstRunFormNow = (path: string) =>
  keepsFirstRunForm(path, panesForWidth(window.innerWidth))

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
  // What is open over the page at `path`, which a change of address always closes. Edit project
  // also holds which Project it was opened for.
  const [opened, setOpened] = useState<{
    screen: Screen
    path: string
    projectId?: number
  } | null>(null)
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

  // Edit project stays on its own Project, not on `current`, until you leave it.
  const editedId = opened?.screen === 'editProject' ? (opened.projectId ?? null) : null
  const unlisted =
    projects.data !== undefined && editedId !== null && !list.some((p) => p.id === editedId)
  const archived = useArchivedProjects({ enabled: unlisted })
  const [lastSeen, setLastSeen] = useState<Project | null>(null)
  const edited = editedProject(editedId, list, archived.data, lastSeen)
  if (edited && edited !== lastSeen) setLastSeen(edited)

  // With no Project left there is none to add to: the page offers to create the first. One being
  // edited is still there to save.
  const needsProject =
    opened?.screen === 'newProject' || (opened?.screen === 'editProject' && !edited)
  const screen = opened && !(firstRun && needsProject) ? opened.screen : null
  const place = openPlace(path, screen, panes)

  useEffect(() => {
    if (current) rememberProject(current.id)
  }, [current])

  const [capturing, setCapturing] = useState(false)

  // `i` opens quick capture from anywhere, except while typing in an input.
  useShortcut('i', () => setCapturing(true))

  // `f` enters the Focus view from the board, except while typing in an input. Not from the
  // other screens here, whose drafts it would throw away.
  useShortcut('f', () => navigate(FOCUS_PATH), place === 'board' && !capturing)

  const closeScreen = () => setOpened(null)

  /** Close the screen that is open, unless you choose to stay with its unsaved changes. */
  const leaveScreen = () => {
    if (mayLeave()) closeScreen()
  }

  /** Go to the Desk, the Board or the Workflows page, from whichever screen is open. */
  function go(to: string) {
    if (to === BOARD_PATH) board.current?.closePage()
    // A screen may be open at the very address `to`, and closes even so.
    if (screen ? leaveFor(to) : navigate(to)) closeScreen()
  }

  /**
   * Leave what is on screen for something else at `to`. Returns whether to go on: you are asked
   * once about the unsaved changes `to` takes off the screen, not again where the address already
   * changed. What takes off a form that `to` keeps must ask `mayLeave()` itself, as `show` does.
   */
  function leaveFor(to: string): boolean {
    if (window.location.pathname !== to) return navigate(to)
    return path !== to || mayLeave()
  }

  /**
   * Open a Project's Edit project over the Board, unless you choose to stay with what is on
   * screen. Returns whether it is open now.
   */
  function editProject(projectId: number): boolean {
    if (screen === 'editProject' && editedId === projectId) return true
    if (!leaveFor(BOARD_PATH)) return false
    // Archived or gone: there is only the Board to go to.
    if (!list.some((p) => p.id === projectId)) {
      closeScreen()
      return false
    }
    setLastId(projectId)
    setOpened({ screen: 'editProject', path: BOARD_PATH, projectId })
    return true
  }
  const projectsLoaded = projects.data !== undefined

  // A Run page may ask for a Project's Track picks, which are in its Edit project.
  const picksTarget = useProjectTrackPicksTarget()
  const showTrackPicks = useEffectEvent(() => {
    const projectId = takeProjectTrackPicks()
    if (projectId !== null) editProject(projectId)
  })
  useEffect(() => {
    // After the effect, as opening it changes state.
    if (picksTarget !== null && projectsLoaded) queueMicrotask(showTrackPicks)
  }, [picksTarget, projectsLoaded])

  // A tapped Notification of a Project Draft asks for that Project's Edit project, whose form
  // then opens the Draft.
  const draftTarget = useProjectDraftTarget()
  const takenDraftTarget = useRef<object | null>(null)
  const showDraftedProject = useEffectEvent((projectId: number) => {
    if (!editProject(projectId)) closeProjectDraft()
  })
  useEffect(() => {
    if (!draftTarget || !projectsLoaded || takenDraftTarget.current === draftTarget) return
    takenDraftTarget.current = draftTarget
    showDraftedProject(draftTarget.projectId)
  }, [draftTarget, projectsLoaded])

  /**
   * Show one of the screens with no address, which takes the Board and what it holds off the page.
   * Over the Workflows page or a Run it opens at the Board's address, so that back returns there,
   * and so that a narrower window, which gives a Run the whole page, doesn't take it away.
   */
  function show(other: Screen) {
    if (screen === other) return // it is open, with what you typed in it
    const at = place === 'workflows' || runIdOfPath(path) !== null ? BOARD_PATH : path
    // Asked whether or not the address changes, as the first Project's form stays through one.
    if (!mayLeave()) return
    leaveUnasked(() => navigate(at))
    setOpened({ screen: other, path: at, projectId: current?.id })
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

  /** Go to a Project's Board with Intake open, as the Desk's line does. */
  function openIntakeIn(projectId: number) {
    if (select(projectId)) openIntake(projectId)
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
  else if (screen === 'settings') body = <Settings projects={list} onClose={leaveScreen} />
  else if (screen === 'archivedProjects') body = <ArchivedProjects onClose={closeScreen} />
  // Before the first run's form: the Project being edited may have been the only one.
  else if (screen === 'editProject' && edited) {
    body = (
      <EditProject key={edited.id} project={edited} onBack={leaveScreen} onDone={closeScreen} />
    )
  } else if (firstRun) {
    body = (
      <CreateProject
        heading="Create your first Project"
        onDone={(p) => leaveUnasked(() => select(p.id))}
        keptAt={keepsFirstRunFormNow}
      />
    )
  } else if (screen === 'newProject') {
    body = (
      <CreateProject
        heading="New Project"
        onDone={(p) => leaveUnasked(() => select(p.id))}
        onBack={leaveScreen}
        onCancel={closeScreen}
      />
    )
  } else if (place !== 'board') {
    body =
      panes === 1 ? (
        <Desk projects={list} onOpenIntake={openIntakeIn} />
      ) : (
        <div className="desk-panes" data-panes={panes}>
          <div className="desk-pane">
            <Desk projects={list} onOpenIntake={openIntakeIn} />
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
            {current.name}{' '}
            <DraftChip project={current} onOpen={() => show('editProject')} />{' '}
            <IdeaBadge projectId={current.id} onOpen={() => show('inbox')} />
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
      {capturing && (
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
          // Inert during capture, so that what appears meanwhile, as the first Project's form
          // once the Projects have loaded, doesn't take the typing.
          inert={capturing}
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

/** Shown beside a Project's name while it has a Draft; it leads to Edit project. */
function DraftChip({ project, onOpen }: { project: Project; onOpen: () => void }) {
  const drafts = useProjectDrafts()
  if (!drafts.data?.some((draft) => draft.project_id === project.id)) return null
  return (
    <button
      type="button"
      className="project-draft-chip"
      aria-label={`Draft of ${project.name}'s Kinds, Areas and Tracks: edit the Project`}
      onClick={onOpen}
    >
      <span className="workflow-draft-mark">Draft</span>
    </button>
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
  /** The way back, which asks about what was typed, and Cancel, which doesn't: none on first run. */
  onBack?: () => void
  onCancel?: () => void
  /** The addresses that keep the form on screen: see `useLeaveGuard`. */
  keptAt?: (path: string) => boolean
}) {
  const create = useCreateProject()
  const mounted = useMounted()

  async function save(values: ProjectFormValues): Promise<boolean> {
    try {
      const project = await create.mutateAsync(values.created)
      if (mounted.current) props.onDone(project)
      return true
    } catch {
      return false // refused: the mutation holds why, and the form shows it
    }
  }

  return (
    <Page>
      <PageHead
        title={props.heading}
        back={props.onBack && { label: 'Back to board', onClick: props.onBack }}
      />
      <ProjectForm
        pending={create.isPending}
        error={create.error?.message ?? null}
        onSubmit={save}
        onCancel={props.onCancel}
        keptAt={props.keptAt}
      />
    </Page>
  )
}

function EditProject({
  project,
  onBack,
  onDone,
}: {
  project: Project
  /** Leaves the page, asking about unsaved changes first. */
  onBack: () => void
  /** Closes the page without asking, by Cancel. */
  onDone: () => void
}) {
  const update = useUpdateProject(project.id)
  const queryClient = useQueryClient()
  // What a save that went through left to say.
  const [notices, setNotices] = useState<string[]>([])
  const [saving, setSaving] = useState(false)

  /** Saves, and discards the opened Draft. Returns whether the save went through. */
  async function save(values: ProjectFormValues, openedDraft: string | null): Promise<boolean> {
    setNotices([])
    setSaving(true)
    try {
      const outcome = await saveOpened(
        () => update.mutateAsync(values.changed),
        openedDraft === null ? null : () => discardProjectDraft(project.id, openedDraft),
      )
      // The Draft is gone, and must not be offered again while the list of them is read.
      if (openedDraft !== null && outcome.discardFailure === null) {
        queryClient.setQueryData<ProjectDraft[]>(PROJECT_DRAFTS_KEY, (drafts) =>
          drafts?.filter((d) => d.project_id !== project.id || d.created_at !== openedDraft),
        )
      }
      void queryClient.invalidateQueries({ queryKey: PROJECT_DRAFTS_KEY })
      setNotices(savedOutcome(outcome))
      return true
    } catch {
      return false // refused: the mutation holds why, and the form shows it
    } finally {
      setSaving(false)
    }
  }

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
        back={{ label: 'Back to board', onClick: onBack }}
      />
      {project.archived && (
        <Callout tone="warning" role="status">
          This Project was archived elsewhere. You can still save your changes; it stays archived.
        </Callout>
      )}
      <ProjectForm
        project={project}
        pending={saving}
        error={update.error?.message ?? null}
        errorData={update.error instanceof ApiError ? update.error.data : undefined}
        notices={saving || update.error ? [] : notices}
        onOutcomeStale={() => {
          update.reset()
          setNotices([])
        }}
        onSubmit={save}
        onCancel={onDone}
      />
    </Page>
  )
}
