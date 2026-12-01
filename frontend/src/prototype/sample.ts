// PROTOTYPE, throwaway. Made-up data covering every state the board can show.
import type { components } from '../api/schema'

type Schemas = components['schemas']
type Task = Schemas['TaskRead']

const ago = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString()

const PROJECTS: Schemas['ProjectRead'][] = ['cdeck', 'homelab', 'blog-engine'].map((name, i) => ({
  id: i + 1,
  name,
  working_dir: `/home/you/Projects/${name}`,
  github_repo: `you/${name}`,
  archived: false,
  parallel_sessions: i === 0,
  created_at: ago(9000),
  updated_at: ago(90),
}))

let nextId = 9001
function task(
  project_id: number,
  column: Task['column'],
  title: string,
  extra: Partial<Task> = {},
): Task {
  const id = nextId++
  return {
    id,
    project_id,
    title,
    body: 'Some detail about the work.\n\n- one thing\n- another thing',
    column,
    position: id,
    finished_at: column === 'done' ? ago(300) : null,
    source_idea_id: null,
    issue_number: null,
    issue_url: null,
    issue_labels: null,
    created_at: ago(5000),
    updated_at: ago(60),
    has_conversation: false,
    has_session: false,
    attach_command: null,
    session_state: null,
    session_state_since: null,
    handoff_note: null,
    worktree_path: null,
    worktree_branch: null,
    worktree_unfinished: false,
    ...extra,
  }
}

const issue = (project: string, number: number, ...labels: string[]) => ({
  issue_number: number,
  issue_url: `https://github.com/you/${project}/issues/${number}`,
  issue_labels: labels,
})
const session = (state: Task['session_state'], minutes: number, id: number) => ({
  has_session: true,
  has_conversation: true,
  attach_command: `tmux attach -t task-${id}`,
  session_state: state,
  session_state_since: ago(minutes),
})
const note = (text: string) => ({
  has_conversation: true,
  handoff_note: { text, is_excerpt: false, by_user: false, at: ago(200) },
})

const TASKS: Task[] = [
  task(1, 'now', 'Redesign the UI so it stops being so grey', {
    ...issue('cdeck', 178, 'enhancement', 'ui'),
    ...session('working', 4, 9001),
  }),
  task(2, 'now', 'Move nightly backups to the new NAS', session('needs_input', 12, 9002)),
  task(1, 'next', 'Stop only the Sessions the user confirmed stopping', {
    ...issue('cdeck', 49, 'bug'),
    ...session('ready', 31, 9003),
  }),
  task(1, 'next', 'Show Sync errors beside the Project switcher', {
    ...issue('cdeck', 181, 'ready-for-agent'),
    ...note('Banner drafted. Next: clear it once a later Sync succeeds, then add a test.'),
  }),
  task(1, 'next', 'Write the Tailscale setup guide'),
  task(1, 'later', 'Per-Project board filters', issue('cdeck', 120, 'enhancement')),
  task(1, 'later', 'Try a second Agent behind the adapter', issue('cdeck', 140, 'needs-info')),
  task(1, 'done', 'Split the Agent behind an adapter', issue('cdeck', 170, 'refactor')),
  task(1, 'done', 'Web push Notifications', issue('cdeck', 101)),
  task(2, 'next', 'Renew the reverse proxy certificates', issue('homelab', 12, 'needs-triage')),
  task(1, 'next', 'Run the linters before each commit', issue('cdeck', 188, 'ready-for-agent')),
  task(1, 'next', 'Worktree removal races a running step', issue('cdeck', 192, 'bug')),
  task(1, 'next', 'Remember the open Column tab', issue('cdeck', 195, 'needs-triage')),
  task(3, 'next', 'Add RSS feed', note('Feed renders. Dates still in the wrong format.')),
]

function board(projectId: number): Schemas['BoardRead'] {
  const column = (name: Task['column']) =>
    TASKS.filter((t) => t.column === name && t.project_id === projectId)
  return {
    now: TASKS.filter((t) => t.column === 'now').map((t) => ({
      ...t,
      project_name: PROJECTS[t.project_id - 1].name,
    })),
    wip: { count: 2, target: 1, cap: 2, over_target: true },
    next: column('next'),
    later: column('later'),
    done: column('done'),
    open_idea_count: 3,
    sync_status: { last_synced_at: ago(3), last_error: null },
    sessions_error: null,
  }
}

const IDEAS: Schemas['IdeaRead'][] = [
  'Colour each Project so Now is readable at a glance',
  'A weekly view of what got done',
  'Dark phone icon',
].map((text, i) => ({
  id: i + 1,
  text,
  project_id: i === 2 ? null : 1,
  project_name: i === 2 ? null : 'cdeck',
  project_archived: i === 2 ? null : false,
  state: 'open',
  created_at: ago(400),
  updated_at: ago(400),
}))

function liveSessions(): Schemas['LiveSessionRead'][] {
  return TASKS.filter((t) => t.has_session).map((t) => ({
    task_id: t.id,
    task_title: t.title,
    project_id: t.project_id,
    project_name: PROJECTS[t.project_id - 1].name,
    started_at: ago(90),
    attach_command: t.attach_command!,
    session_state: t.session_state,
    session_state_since: t.session_state_since,
    usage: {
      context_percentage: 42,
      five_hour: { used_percentage: 63, resets_at: ago(-120) },
      seven_day: { used_percentage: 28, resets_at: ago(-4000) },
    } as Schemas['UsageRead'],
  }))
}

/** The sample answer to a request, or undefined to refuse it. */
export function sampleResponse(method: string, path: string, query: URLSearchParams): unknown {
  if (method !== 'GET') return undefined
  let match: RegExpExecArray | null
  if (path === '/projects') return query.get('archived') ? [] : PROJECTS
  if ((match = /^\/projects\/(\d+)\/board$/.exec(path))) return board(Number(match[1]))
  if (/^\/projects\/\d+\/parallel-sessions$/.test(path)) return { available: true, unavailable_reason: null }
  if (path === '/sessions') return liveSessions()
  if ((match = /^\/tasks\/(\d+)$/.exec(path))) return TASKS.find((t) => t.id === Number(match![1]))
  if (/^\/tasks\/\d+\/comments$/.test(path)) return { comments: [], hidden_count: 0 }
  if (path === '/ideas') return IDEAS
  if (path === '/starter-skills') return []
  return undefined
}
