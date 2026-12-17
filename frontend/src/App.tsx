import {
  Fragment,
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
  useIsBoardPage,
} from './navigation'
import { projectColourStyle } from './projects/colour'
import { pickProject, readLastProjectId, rememberProject } from './projects/lastProject'
import { ProjectForm } from './projects/ProjectForm'
import { Board, type BoardHandle } from './tasks/Board'
import { SyncNow } from './tasks/SyncNow'
import { LabelFilter } from './tasks/LabelFilter'
import { SessionsMenu } from './tasks/SessionsMenu'
import { IdeaBadge } from './ideas/IdeaBadge'
import { Inbox } from './ideas/Inbox'
import { QuickCapture } from './ideas/QuickCapture'
import { useShortcut } from './shortcuts'
import { useTouchInput } from './touch'
import { mayLeave } from './leaveGuard'
import { usePanes, useNarrowScreen } from './layout'
import { BottomTabs } from './BottomTabs'
import { HeaderMenu } from './HeaderMenu'
import { hasCaptureButton, headerControls, type HeaderControl } from './headerControls'
import { Settings } from './settings/Settings'
import { Page, PageHead } from './page'
import { closeProjectTrackPicks, useProjectTrackPicksTarget } from './workflows/overlays'
import { Desk } from './desk/Desk'
import { EvidencePane, RunPane } from './workflows/RunPage'
import { useDesk } from './desk/api'
import { deskNavCount } from './desk/deskView'
import { onTaskOpening } from './tasks/taskOpening'
import { BackupBanner } from './backups/BackupBanner'
import { NotificationsMenu } from './webPush/NotificationsMenu'

type Mode = 'board' | 'create' | 'edit' | 'archived' | 'inbox' | 'settings'

export default function App() {
  const projects = useProjects()
  // A Run page's header may ask for a Project's Track picks, which are in its edit form.
  const picksTarget = useProjectTrackPicksTarget()
  const [lastId, setLastId] = useState<number | null>(() => picksTarget ?? readLastProjectId())
  const [mode, setMode] = useState<Mode>(picksTarget === null ? 'board' : 'edit')
  useEffect(closeProjectTrackPicks, [])
  // The Task the next Board mounted is to open with.
  const [openTaskId, setOpenTaskId] = useState<number | null>(null)
  // The Board, while it is on screen.
  const board = useRef<BoardHandle>(null)
  // Per Project, until cleared or the page is reloaded.
  const [labelFilters, setLabelFilters] = useState<Record<number, string[]>>({})
  const narrow = useNarrowScreen()
  const touch = useTouchInput()
  const panes = usePanes()
  const deskCount = deskNavCount(useDesk().data?.needs_you)
  const boardPage = useIsBoardPage()

  const list = projects.data ?? []
  // Fall back to the first Project when the remembered one is gone (or never set).
  const current = pickProject(list, lastId)

  useEffect(() => {
    if (current) rememberProject(current.id)
  }, [current])

  const [capturing, setCapturing] = useState(false)

  // `i` opens quick capture from anywhere, except while typing in an input.
  useShortcut('i', () => setCapturing(true))

  // `f` enters the Focus view from the board, except while typing in an input. Not from the
  // other screens here, whose drafts it would throw away.
  useShortcut('f', () => navigate(FOCUS_PATH), mode === 'board' && boardPage && !capturing)

  /** Go to the Desk or the Board, from whichever screen is open. */
  function go(path: string) {
    if (path === BOARD_PATH) board.current?.closePage()
    setMode('board')
    navigate(path)
  }

  /** Show another of the screens here, which takes the Board and what it holds off the page. */
  function show(other: Mode) {
    if (mayLeave()) setMode(other)
  }

  /** Go to a Project's Board, unless you choose to stay. Returns whether it went. */
  function select(id: number): boolean {
    if (!mayLeave()) return false
    setLastId(id)
    setMode('board')
    setOpenTaskId(null)
    navigate(BOARD_PATH)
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

  if (projects.isPending) return <main style={{ padding: '2rem' }}>Loading…</main>
  // A failed refetch, as while cdeck restarts, keeps what was last loaded, and any open drafts.
  if (!projects.data) {
    return (
      <main style={{ padding: '2rem' }}>
        <p role="alert">Backend unreachable.</p>
      </main>
    )
  }

  const firstRun = list.length === 0

  const projectSwitcher = !firstRun && current && (
    <select
      className="project-switcher"
      aria-label="Project"
      value={current.id}
      onChange={(e) => select(Number(e.target.value))}
      // However long the name, it is cut short: in the phone layout to the room the other controls
      // leave, in the wide one to the width of the header.
      style={{
        ...projectColourStyle(current),
        textOverflow: 'ellipsis',
        ...(narrow ? { flex: '1 1 0', minWidth: 0 } : { maxWidth: '100%' }),
      }}
    >
      {list.map((p) => (
        <option key={p.id} value={p.id}>
          {p.name}
        </option>
      ))}
    </select>
  )

  const controlElements: Record<HeaderControl, ReactNode> = {
    desk: (
      <button
        aria-current={!boardPage && mode === 'board' ? 'page' : undefined}
        aria-label={deskCount ? `Desk, ${deskCount.label}` : undefined}
        onClick={() => go(DESK_PATH)}
      >
        Desk{deskCount && ` ${deskCount.text}`}
      </button>
    ),
    board: (
      <button
        aria-current={boardPage && mode === 'board' ? 'page' : undefined}
        onClick={() => go(BOARD_PATH)}
      >
        Board
      </button>
    ),
    focusView: (
      <button data-variant="primary" onClick={() => navigate(FOCUS_PATH)}>
        Focus view
      </button>
    ),
    inbox: <button onClick={() => show('inbox')}>Inbox</button>,
    notifications: <NotificationsMenu />,
    workflows: <button onClick={() => navigate(WORKFLOWS_PATH)}>Workflows</button>,
    newProject: <button onClick={() => show('create')}>New project</button>,
    editProject: <button onClick={() => show('edit')}>Edit project</button>,
    archivedProjects: <button onClick={() => show('archived')}>Archived projects</button>,
    settings: <button onClick={() => show('settings')}>Settings</button>,
  }
  const captureButton = (
    <button onClick={() => setCapturing(true)} style={{ flexShrink: 0, whiteSpace: 'nowrap' }}>
      Capture idea
    </button>
  )
  const render = (controls: HeaderControl[]) =>
    controls.map((control) => <Fragment key={control}>{controlElements[control]}</Fragment>)
  const { direct, rare } = headerControls(!firstRun, narrow)

  return (
    <>
      <header
        className="app-header"
        style={{
          display: 'flex',
          alignItems: 'center',
          flexWrap: narrow ? undefined : 'wrap',
          gap: narrow ? '0.5rem' : '1rem',
          padding: narrow ? '0.5rem 0.75rem' : '0.75rem 2rem',
        }}
      >
        {narrow ? (
          <>
            {projectSwitcher || <strong style={{ marginRight: 'auto' }}>cdeck</strong>}
            {captureButton}
            <SessionsMenu />
            <HeaderMenu key="menu" label="Menu">{render([...direct, ...rare])}</HeaderMenu>
          </>
        ) : (
          <>
            <strong className="brand">cdeck</strong>
            {projectSwitcher}
            {hasCaptureButton(narrow, touch) && captureButton}
            {render(direct)}
            <HeaderMenu key="more" label="More">{render(rare)}</HeaderMenu>
            <SessionsMenu />
          </>
        )}
      </header>
      {capturing && (
        <QuickCapture
          projects={list}
          defaultProjectId={current?.id ?? null}
          onClose={() => setCapturing(false)}
        />
      )}
      <main
        // In the phone layout long names and messages wrap rather than widen the page.
        style={narrow ? { padding: '0.75rem', overflowWrap: 'anywhere' } : { padding: '2rem' }}
        className={narrow ? 'has-bottom-tabs' : undefined}
      >
        <BackupBanner />
        {mode === 'inbox' ? (
          // Ideas work with no Projects at all, so the Inbox is reachable on first run too.
          <Inbox projects={list} />
        ) : mode === 'settings' ? (
          // Global skills need no Project, so it is reachable on first run too.
          <Settings projects={list} onClose={() => setMode('board')} />
        ) : mode === 'archived' ? (
          <ArchivedProjects onClose={() => setMode('board')} />

        ) : firstRun ? (
          <CreateProject
            heading="Create your first Project"
            onDone={(p) => select(p.id)}
            onCancel={undefined}
          />
        ) : mode === 'create' ? (
          <CreateProject
            heading="New Project"
            onDone={(p) => select(p.id)}
            onCancel={() => setMode('board')}
          />
        ) : mode === 'board' && !boardPage ? (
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
        ) : mode === 'edit' && current ? (
          <EditProject
            key={current.id}
            project={current}
            onDone={() => setMode('board')}
          />
        ) : (
          current && (
            <>
              <div className="board-head">
                <h1>
                  {current.name}{' '}
                  <IdeaBadge projectId={current.id} onOpen={() => show('inbox')} />
                </h1>
                <div className="board-actions">
                  <LabelFilter
                    projectId={current.id}
                    chosen={labelFilters[current.id] ?? []}
                    onChange={(chosen) =>
                      setLabelFilters((all) => ({ ...all, [current.id]: chosen }))
                    }
                  />
                  {current.github_repo && (
                    <SyncNow key={`sync-${current.id}`} projectId={current.id} />
                  )}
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
                labelFilter={labelFilters[current.id] ?? []}
                onClearLabelFilter={() =>
                  setLabelFilters((all) => ({ ...all, [current.id]: [] }))
                }
              />
            </>
          )
        )}
      </main>
      <BottomTabs onSelect={go} />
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
        onSubmit={(values) => update.mutate(values, { onSuccess: onDone })}
        onCancel={onDone}
      />
    </Page>
  )
}
