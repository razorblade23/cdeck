import { useEffect, useState } from 'react'
import {
  useArchivedProjects,
  useCreateProject,
  useProjects,
  useSetArchived,
  useUpdateProject,
  type Project,
} from './projects/api'
import { FOCUS_PATH, navigate } from './navigation'
import { pickProject, readLastProjectId, rememberProject } from './projects/lastProject'
import { ProjectForm } from './projects/ProjectForm'
import { Board } from './tasks/Board'
import { SyncNow } from './tasks/SyncNow'
import { SessionsMenu } from './tasks/SessionsMenu'
import { IdeaBadge } from './ideas/IdeaBadge'
import { Inbox } from './ideas/Inbox'
import { QuickCapture } from './ideas/QuickCapture'
import { useShortcut } from './shortcuts'
import { useNarrowScreen } from './layout'
import { HeaderMenu } from './HeaderMenu'
import { projectHue } from './prototype/projectHue'
import { Settings } from './settings/Settings'
import { NotificationsMenu } from './webPush/NotificationsMenu'

type Mode = 'board' | 'create' | 'edit' | 'archived' | 'inbox' | 'settings'

export default function App() {
  const projects = useProjects()
  const [lastId, setLastId] = useState<number | null>(readLastProjectId)
  const [mode, setMode] = useState<Mode>('board')
  const [openTaskId, setOpenTaskId] = useState<number | null>(null)
  const narrow = useNarrowScreen()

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
  useShortcut('f', () => navigate(FOCUS_PATH), mode === 'board' && !capturing)

  function select(id: number) {
    setLastId(id)
    setMode('board')
    setOpenTaskId(null)
  }

  /** Jump to another Project's board with a Task's detail panel open (from the Now strip). */
  function openTaskIn(projectId: number, taskId: number) {
    select(projectId)
    setOpenTaskId(taskId)
  }

  if (projects.isPending) return <main style={{ padding: '2rem' }}>Loading…</main>
  // A failed refetch, as while cdeck restarts, keeps what was last loaded, and any open drafts.
  if (!projects.data) return <main style={{ padding: '2rem' }}>Backend unreachable.</main>

  const firstRun = list.length === 0

  const projectSwitcher = !firstRun && current && (
    <select
      aria-label="Project"
      className="project-switcher"
      value={current.id}
      onChange={(e) => select(Number(e.target.value))}
      // However long the name, it is cut short: in the phone layout to the room the other controls
      // leave, in the wide one to the width of the header.
      style={{
        ...projectHue(current.id),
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

  // PROTOTYPE: the rarely used controls sit behind More in the wide layout, and last in the
  // phone layout's menu.
  const mainControls = (
    <>
      <button data-kind="primary" onClick={() => navigate(FOCUS_PATH)}>Focus view</button>
      <button onClick={() => setMode('inbox')}>Inbox</button>
      <NotificationsMenu />
    </>
  )
  const rareControls = (
    <>
      {!firstRun && <button onClick={() => setMode('create')}>New project</button>}
      {current && <button onClick={() => setMode('edit')}>Edit project</button>}
      <button onClick={() => setMode('archived')}>Archived projects</button>
      <button onClick={() => setMode('settings')}>Settings</button>
    </>
  )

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
          borderBottom: '1px solid #8884',
        }}
      >
        {narrow ? (
          <>
            {projectSwitcher || <strong style={{ marginRight: 'auto' }}>cdeck</strong>}
            <button
              onClick={() => setCapturing(true)}
              style={{ flexShrink: 0, whiteSpace: 'nowrap' }}
            >
              Capture idea
            </button>
            <SessionsMenu />
            <HeaderMenu>
              {mainControls}
              {rareControls}
            </HeaderMenu>
          </>
        ) : (
          <>
            <strong className="brand">cdeck</strong>
            {projectSwitcher}
            {mainControls}
            <HeaderMenu label="More">{rareControls}</HeaderMenu>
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
      >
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
        ) : mode === 'edit' && current ? (
          <EditProject
            key={current.id}
            project={current}
            onDone={() => setMode('board')}
          />
        ) : (
          current && (
            <>
              <h1 style={{ overflowWrap: 'anywhere' }}>
                {current.name}{' '}
                <IdeaBadge projectId={current.id} onOpen={() => setMode('inbox')} />
              </h1>
              <ArchiveButton key={`archive-${current.id}`} project={current} />
              {current.github_repo && (
                <SyncNow key={`sync-${current.id}`} projectId={current.id} />
              )}
              <Board
                key={current.id}
                projectId={current.id}
                initialOpenTaskId={openTaskId}
                onOpenInProject={openTaskIn}
              />
            </>
          )
        )}
      </main>
    </>
  )
}

function ArchiveButton({ project }: { project: Project }) {
  const archive = useSetArchived(project.id)
  return (
    <>
      <button data-kind="danger" disabled={archive.isPending} onClick={() => archive.mutate(true)}>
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
    <>
      <h1>{props.heading}</h1>
      <ProjectForm
        submitLabel="Create"
        pending={create.isPending}
        error={create.error?.message ?? null}
        onSubmit={(values) => create.mutate(values, { onSuccess: props.onDone })}
        onCancel={props.onCancel}
      />
    </>
  )
}

function EditProject({ project, onDone }: { project: Project; onDone: () => void }) {
  const update = useUpdateProject(project.id)
  return (
    <>
      <h1 style={{ overflowWrap: 'anywhere' }}>Edit {project.name}</h1>
      <ProjectForm
        project={project}
        submitLabel="Save"
        pending={update.isPending}
        error={update.error?.message ?? null}
        onSubmit={(values) => update.mutate(values, { onSuccess: onDone })}
        onCancel={onDone}
      />
    </>
  )
}
