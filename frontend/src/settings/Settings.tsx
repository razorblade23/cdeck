import { useState } from 'react'
import { useAgentName, useAgents, useSetDefaultAgent } from '../agents/api'
import { agentName, installedAgents } from '../agents/agents'
import { useNarrowScreen } from '../layout'
import type { Project } from '../projects/api'
import { useModels } from '../tasks/api'
import {
  type AgentModels,
  defaultModelOptions,
  fromOptionValue,
  optionValue,
} from '../tasks/modelChoices'
import {
  useSetDefaultModel,
  useSetStarterSkill,
  useSkillListing,
  useStarterSkills,
  type Skill,
} from './api'
import { Backends } from './Backends'
import { CLAUDE_CODE_KEY, switchedOn } from './starterSkills'

/**
 * The Settings page: the global Default model, the Backends, and the skills the Agent lists,
 * globally and for each of these Projects, each to be switched on or off as a Starter skill, per
 * Agent. `onClose` goes back to the board.
 */
export function Settings({ projects, onClose }: { projects: Project[]; onClose: () => void }) {
  const narrow = useNarrowScreen()
  return (
    // In the phone layout, controls big enough to tap.
    <div className={narrow ? 'phone-column' : undefined} style={{ maxWidth: '40rem' }}>
      <h1>Settings</h1>
      <button onClick={onClose}>Back to board</button>
      <DefaultAgent />
      <DefaultModel />
      <Backends />
      <StarterSkills projects={projects} />
    </div>
  )
}

/**
 * The Starter skills, kept per Agent: the skills one Agent lists, globally and for each Project,
 * each to be switched on or off. With two or more installed Agents, a list chooses whose; it
 * starts on the default Agent.
 */
function StarterSkills({ projects }: { projects: Project[] }) {
  const agents = useAgents()
  const [chosen, setChosen] = useState<string | null>(null)
  const installed = installedAgents(agents.data)
  const key = chosen ?? agents.data?.default ?? CLAUDE_CODE_KEY
  const name = agentName(agents.data, key)
  return (
    <>
      <h2>Starter skills</h2>
      {installed.length >= 2 && (
        <label>
          Agent:{' '}
          <select value={key} onChange={(e) => setChosen(e.target.value)}>
            {installed.map((agent) => (
              <option key={agent.key} value={agent.key}>
                {agent.display_name}
              </option>
            ))}
          </select>
        </label>
      )}
      <p>
        Switch on the {name} skills you want as Starter skills. They are listed by {name} as you
        open each section, and offered only when a Task is Started with {name}.
      </p>
      {/* Keyed by Agent, so that another Agent's sections are listed afresh. */}
      <section key={key} aria-labelledby="global-skills">
        <h3 id="global-skills">Global</h3>
        <SkillList agent={key} projectId={null} />
      </section>
      <h3>Projects</h3>
      {projects.length === 0 && <p>No Projects.</p>}
      {projects.map((p) => (
        <ProjectSkills key={`${key}/${p.id}`} agent={key} project={p} />
      ))}
    </>
  )
}

/**
 * The default Agent, which a Start opens its Session with unless another is chosen. Only installed
 * Agents are offered. A change is saved at once.
 */
function DefaultAgent() {
  const agents = useAgents()
  const set = useSetDefaultAgent()
  // While a change is saved, it shows, rather than the setting it replaces.
  const value = set.isPending ? set.variables : agents.data?.default
  const installed = installedAgents(agents.data)

  return (
    <section aria-labelledby="default-agent">
      <h2 id="default-agent">Default Agent</h2>
      <p>The Agent a Task is Started with when you don't choose another.</p>
      {agents.error && <p role="alert">Could not load the Agents: {agents.error.message}</p>}
      {agents.data && (
        <select
          aria-labelledby="default-agent"
          value={value}
          disabled={set.isPending}
          onChange={(e) => set.mutate(e.target.value)}
        >
          {/* The default stays shown even if it is no longer installed. */}
          {!installed.some((agent) => agent.key === value) && (
            <option value={value}>{value}</option>
          )}
          {installed.map((agent) => (
            <option key={agent.key} value={agent.key}>
              {agent.display_name}
            </option>
          ))}
        </select>
      )}
      {set.error && <p role="alert">Could not save the Default Agent: {set.error.message}</p>}
    </section>
  )
}

/**
 * The Default model of each installed Agent, which a Start or a Dispatch left on Default runs with
 * for that Agent. A change is saved at once.
 */
function DefaultModel() {
  const models = useModels()

  return (
    <section aria-labelledby="default-model">
      <h2 id="default-model">Default model</h2>
      <p>The model a Task or a Workflow runs with when you leave its model on Default.</p>
      {models.error && <p role="alert">Could not load the models: {models.error.message}</p>}
      {models.data?.agents.map((agent) => (
        <AgentDefaultModel key={agent.key} agent={agent} />
      ))}
    </section>
  )
}

/** One Agent's picker: its own, then its models. With no models listed, only its own. */
function AgentDefaultModel({ agent }: { agent: AgentModels }) {
  const set = useSetDefaultModel()
  // While a change is saved, it shows, rather than the setting it replaces.
  const value = set.isPending ? set.variables.model : agent.default_model
  const label = `${agent.agent} model`

  return (
    <div>
      <label>
        {label}{' '}
        <select
          value={optionValue(value)}
          disabled={set.isPending}
          onChange={(e) =>
            set.mutate({ agent: agent.key, model: fromOptionValue(e.target.value) })
          }
        >
          {defaultModelOptions(agent, value).map((option) => (
            <option key={optionValue(option.value)} value={optionValue(option.value)}>
              {option.label}
            </option>
          ))}
        </select>
      </label>
      {set.error && (
        <p role="alert">Could not save the Default model of {agent.agent}: {set.error.message}</p>
      )}
    </div>
  )
}

/** A Project's section, whose skills are listed only while it is expanded. */
function ProjectSkills({ agent, project }: { agent: string; project: Project }) {
  const [open, setOpen] = useState(false)
  return (
    <details onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary style={{ cursor: 'pointer', padding: '0.5rem 0', overflowWrap: 'anywhere' }}>
        {project.name}
      </summary>
      {open && <SkillList agent={agent} projectId={project.id} />}
    </details>
  )
}

/**
 * The skills of one section. A Starter skill that the Agent no longer lists comes first, marked
 * as missing. While the listing is under way, or after it failed, the Starter skills show alone.
 */
function SkillList({ agent: agentKey, projectId }: { agent: string; projectId: number | null }) {
  const listing = useSkillListing(projectId, agentKey)
  const agent = useAgentName(agentKey)
  const saved = useStarterSkills()
  const on = switchedOn(saved.data ?? [], agentKey, projectId)
  const listed: Skill[] | undefined = listing.data
  const listedNames = new Set(listed?.map((s) => s.name))
  const unlisted = [...on].filter((name) => !listedNames.has(name))
  const rows = [
    ...unlisted.map((name) => ({ name, description: '', missing: listed !== undefined })),
    ...(listed ?? []).map((skill) => ({ ...skill, missing: false })),
  ]

  return (
    <>
      {listing.isPending && <p role="status">Asking {agent} for its skills…</p>}
      {listing.error && (
        <p role="alert" style={{ overflowWrap: 'anywhere' }}>
          Could not list the skills: {listing.error.message}
        </p>
      )}
      {saved.error && (
        <p role="alert">
          Could not load the Starter skills: {saved.error.message}
        </p>
      )}
      {/* Not before it is known which are on, so that none is shown as off for want of that. */}
      {saved.data && (
        <>
          {listed && rows.length === 0 && (
            <p>
              {projectId === null
                ? `${agent} lists no skills.`
                : `${agent} lists no skills of this Project’s own.`}
            </p>
          )}
          <ul style={{ listStyle: 'none', padding: 0, display: 'grid', gap: '1rem' }}>
            {rows.map((row) => (
              <SkillRow
                key={row.name}
                agentKey={agentKey}
                projectId={projectId}
                on={on.has(row.name)}
                {...row}
              />
            ))}
          </ul>
        </>
      )}
    </>
  )
}

function SkillRow(props: {
  agentKey: string
  projectId: number | null
  name: string
  description: string
  on: boolean
  missing: boolean
}) {
  const agent = useAgentName(props.agentKey)
  const set = useSetStarterSkill()
  return (
    <li style={{ overflowWrap: 'anywhere' }}>
      <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
        <input
          type="checkbox"
          checked={props.on}
          disabled={set.isPending}
          onChange={(e) =>
            set.mutate({
              project_id: props.projectId,
              name: props.name,
              on: e.target.checked,
              agent: props.agentKey,
            })
          }
        />
        <span style={{ minWidth: 0 }}>{props.name}</span>
      </label>
      {props.missing && (
        <small className="warning" style={{ display: 'block' }}>
          <strong>Missing</strong>: {agent} no longer lists it.
        </small>
      )}
      {props.description && (
        <small
          title={props.description}
          className="muted"
          style={{
            display: '-webkit-box',
            WebkitBoxOrient: 'vertical',
            WebkitLineClamp: 2,
            overflow: 'hidden',
          }}
        >
          {props.description}
        </small>
      )}
      {set.error && (
        <p role="alert" style={{ margin: 0 }}>
          {set.error.message}
        </p>
      )}
    </li>
  )
}
