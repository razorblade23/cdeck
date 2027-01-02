import { useState, type CSSProperties, type ReactNode } from 'react'
import { useAgentName, useAgents, useSetDefaultAgent } from '../agents/api'
import { agentName, installedAgents } from '../agents/agents'
import { DOCS_URL } from '../docsSite'
import { Icon } from '../icons'
import { useNarrowScreen } from '../layout'
import { Callout, Page, PageHead, Panel } from '../page'
import { projectColourStyle } from '../projects/colour'
import type { Project } from '../projects/api'
import { useModels } from '../tasks/api'
import {
  useContinueFreshOffer,
  useSetContinueFreshPercentage,
  useSetContinueFreshShown,
} from '../tasks/continueFreshOfferApi'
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
import { Mark, SavedMarkArea } from './MarkArea'
import { NumberSetting } from './NumberSetting'
import { CLAUDE_CODE_KEY, switchedOn } from './starterSkills'
import {
  useSetStepMemoryGigabytes,
  useSetStepMemoryLimited,
  useStepMemory,
} from './stepMemoryApi'
import { useSavedMark } from './useSavedMark'

/**
 * The Settings page: the global Default model, the Backends, and the skills the Agent lists,
 * globally and for each of these Projects, each to be switched on or off as a Starter skill, per
 * Agent. Each change is saved as it is made, and says so beside its control. `onClose` goes back to
 * the board.
 */
export function Settings({ projects, onClose }: { projects: Project[]; onClose: () => void }) {
  const narrow = useNarrowScreen()
  return (
    <Page wide>
      <PageHead title="Settings" back={{ label: 'Back to board', onClick: onClose }}>
        <a className="page-head-docs" href={DOCS_URL} target="_blank" rel="noreferrer">
          <Icon name="book" />
          Documentation
        </a>
      </PageHead>
      <p className="page-note">Changes are saved as you make them.</p>
      <SavedMarkArea>
        {/* In the phone layout, controls big enough to tap. */}
        <div className={narrow ? 'page-panels phone-column' : 'page-panels'}>
          <div className="panel-pair">
            <DefaultAgent />
            <DefaultModel />
          </div>
          <ContinueFreshOffer />
          <MemoryPerStep />
          <Backends />
          <StarterSkills projects={projects} />
        </div>
      </SavedMarkArea>
    </Page>
  )
}

/**
 * The Starter skills, kept per Agent: the skills one Agent lists, globally and for each Project,
 * each to be switched on or off. Global and each Project are a collapsed section, listed only
 * while expanded. With two or more installed Agents, a list chooses whose; it
 * starts on the default Agent.
 */
function StarterSkills({ projects }: { projects: Project[] }) {
  const agents = useAgents()
  const [chosen, setChosen] = useState<string | null>(null)
  const installed = installedAgents(agents.data)
  const key = chosen ?? agents.data?.default ?? CLAUDE_CODE_KEY
  const name = agentName(agents.data, key)
  return (
    <Panel
      id="starter-skills"
      icon="zap"
      title="Starter skills"
      description={
        <>
          Switch on the {name} skills you want as Starter skills. They are listed by {name} as you
          open each section, and offered only when a Task is Started with {name}.
        </>
      }
    >
      {installed.length >= 2 && (
        <label className="field field-inline">
          <span className="field-label">Agent</span>
          <select value={key} onChange={(e) => setChosen(e.target.value)}>
            {installed.map((agent) => (
              <option key={agent.key} value={agent.key}>
                {agent.display_name}
              </option>
            ))}
          </select>
        </label>
      )}
      {/* Keyed by Agent, so that another Agent's sections are collapsed and listed afresh. */}
      <section key={key} className="skill-group" aria-label="Global">
        <SkillSection agent={key} projectId={null} name="Global" />
      </section>
      <section className="skill-group" aria-labelledby="project-skills">
        <h3 id="project-skills">Projects</h3>
        {projects.length === 0 && <p className="panel-empty">No Projects.</p>}
        <div className="skill-projects">
          {projects.map((p) => (
            <SkillSection
              key={`${key}/${p.id}`}
              agent={key}
              projectId={p.id}
              name={
                <span className="desk-project" style={projectColourStyle(p) as CSSProperties}>
                  {p.name}
                </span>
              }
            />
          ))}
        </div>
      </section>
    </Panel>
  )
}

/**
 * The default Agent, which a Start opens its Session with unless another is chosen. Only installed
 * Agents are offered. A change is saved at once.
 */
function DefaultAgent() {
  const agents = useAgents()
  const set = useSetDefaultAgent()
  const mark = useSavedMark({ id: 'default-agent', name: 'Default Agent' })
  // While a change is saved, it shows, rather than the setting it replaces.
  const value = set.isPending ? set.variables : agents.data?.default
  const installed = installedAgents(agents.data)

  return (
    <Panel
      id="default-agent"
      icon="bot"
      title="Default Agent"
      description="The Agent a Task is Started with when you don't choose another."
    >
      {agents.error && <p role="alert">Could not load the Agents: {agents.error.message}</p>}
      {agents.data && (
        <div className="panel-select-row">
          <select
            className="panel-select"
            aria-labelledby="default-agent"
            value={value}
            disabled={set.isPending}
            onChange={(e) => set.mutate(e.target.value, { onSuccess: mark.begin() })}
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
          <Mark saved={mark.saved} />
        </div>
      )}
      {set.error && <p role="alert">Could not save the Default Agent: {set.error.message}</p>}
    </Panel>
  )
}

/**
 * Whether the bars over a Terminal offer Continue fresh, and from which Context use. A change is
 * saved at once: the switch as you flip it, the percentage as you leave the field or press Enter.
 */
function ContinueFreshOffer() {
  const offer = useContinueFreshOffer()
  const setShown = useSetContinueFreshShown()
  const setPercentage = useSetContinueFreshPercentage()
  const mark = useSavedMark({ id: 'continue-fresh', name: 'Offer it in the bars' })
  const saved = offer.data

  return (
    <Panel
      id="continue-fresh"
      icon="note"
      title="Continue fresh"
      description="Offer Continue fresh in the bar over a Terminal once a Session’s context is this full, in any Project. The Task panel has it at any time."
    >
      {offer.error && <p role="alert">Could not load the setting: {offer.error.message}</p>}
      {saved && (
        <div className="fields">
          <label className="setting-row">
            <span className="setting-text">
              <span className="setting-name">
                <span className="setting-label">Offer it in the bars</span>
                <Mark saved={mark.saved} />
              </span>
            </span>
            <input
              type="checkbox"
              role="switch"
              className="switch"
              checked={setShown.isPending ? setShown.variables : saved.shown}
              disabled={setShown.isPending}
              onChange={(e) => setShown.mutate(e.target.checked, { onSuccess: mark.begin() })}
            />
          </label>
          <NumberSetting
            id="continue-fresh-percentage"
            label="Context use, in percent"
            min={1}
            max={100}
            saved={saved.percentage}
            set={setPercentage}
            hint="The percentage is of the auto-compact window, or of the model’s whole window with auto-compact off, so the same figure can mean quite different amounts."
          />
        </div>
      )}
      {setShown.error && <p role="alert">Could not save: {setShown.error.message}</p>}
    </Panel>
  )
}

/**
 * The memory limit of each step of a Run. A change is saved at once: the switch as you flip it,
 * the number as you leave the field or press Enter.
 */
function MemoryPerStep() {
  const setting = useStepMemory()
  const setLimited = useSetStepMemoryLimited()
  const setGigabytes = useSetStepMemoryGigabytes()
  const mark = useSavedMark({ id: 'step-memory', name: 'Limit the memory of each step' })
  const saved = setting.data
  const limited = setLimited.isPending ? setLimited.variables : saved?.limited

  return (
    <Panel
      id="step-memory"
      icon="layers"
      title="Memory per step"
      description="The most memory one step of a Run may use, with all it starts. A step that needs more fails alone, and cdeck and other steps go on."
    >
      {setting.error && <p role="alert">Could not load the setting: {setting.error.message}</p>}
      {setting.isPending && <p className="muted">Loading…</p>}
      {saved && (
        <div className="fields">
          {saved.problem && (
            <Callout tone="warning">
              Steps have no memory limit on this machine. {saved.problem}
            </Callout>
          )}
          <label className="setting-row">
            <span className="setting-text">
              <span className="setting-name">
                <span className="setting-label">Limit the memory of each step</span>
                <Mark saved={mark.saved} />
              </span>
            </span>
            <input
              type="checkbox"
              role="switch"
              className="switch"
              checked={limited}
              disabled={setLimited.isPending}
              onChange={(e) => setLimited.mutate(e.target.checked, { onSuccess: mark.begin() })}
            />
          </label>
          <NumberSetting
            id="step-memory-gigabytes"
            label="Limit, in GB"
            min={1}
            max={1024}
            saved={saved.gigabytes}
            set={setGigabytes}
            disabled={!limited}
            hint="A change applies to steps that start after it."
          />
        </div>
      )}
      {setLimited.error && <p role="alert">Could not save: {setLimited.error.message}</p>}
    </Panel>
  )
}

/**
 * The Default model of each installed Agent, which a Start or a Dispatch left on Default runs with
 * for that Agent. A change is saved at once.
 */
function DefaultModel() {
  const models = useModels()

  return (
    <Panel
      id="default-model"
      icon="sparkle"
      title="Default model"
      description="The model a Task or a Workflow runs with when you leave its model on Default."
    >
      {models.error && <p role="alert">Could not load the models: {models.error.message}</p>}
      <div className="fields">
        {models.data?.agents.map((agent) => (
          <AgentDefaultModel key={agent.key} agent={agent} />
        ))}
      </div>
    </Panel>
  )
}

/** One Agent's picker: its own, then its models. With no models listed, only its own. */
function AgentDefaultModel({ agent }: { agent: AgentModels }) {
  const set = useSetDefaultModel()
  // While a change is saved, it shows, rather than the setting it replaces.
  const value = set.isPending ? set.variables.model : agent.default_model
  const label = `${agent.agent} model`
  const mark = useSavedMark({ id: `default-model:${agent.key}`, name: label })

  return (
    <div>
      <label className="field">
        <span className="field-label">
          {label}
          <Mark saved={mark.saved} />
        </span>
        <select
          value={optionValue(value)}
          disabled={set.isPending}
          onChange={(e) =>
            set.mutate(
              { agent: agent.key, model: fromOptionValue(e.target.value) },
              { onSuccess: mark.begin() },
            )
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

/**
 * One section of Starter skills, Global (`projectId` null) or a Project's, expanded by its name.
 * Its skills are listed only while it is expanded, and afresh each time it is.
 */
function SkillSection(props: { agent: string; projectId: number | null; name: ReactNode }) {
  const [open, setOpen] = useState(false)
  return (
    <details className="disclosure" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        <Icon name="chevronRight" className="disclosure-chevron" />
        {props.name}
      </summary>
      <div className="disclosure-body">
        {open && <SkillList agent={props.agent} projectId={props.projectId} />}
      </div>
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
      {listing.isPending && (
        <p role="status" className="panel-empty loading-line">
          Asking {agent} for its skills…
        </p>
      )}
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
            <p className="panel-empty">
              {projectId === null
                ? `${agent} lists no skills.`
                : `${agent} lists no skills of this Project’s own.`}
            </p>
          )}
          <ul className="row-list" hidden={rows.length === 0}>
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
  const mark = useSavedMark({
    id: `skill:${props.agentKey}/${props.projectId}/${props.name}`,
    name: props.name,
  })
  return (
    <li className="skill-row">
      <label className="setting-row">
        <span className="setting-text">
          <span className="setting-name setting-name-tight">
            <span className="setting-label">{props.name}</span>
            <Mark saved={mark.saved} />
          </span>
          {props.missing && (
            <span className="setting-description warning">
              <strong>Missing</strong>: {agent} no longer lists it.
            </span>
          )}
          {props.description && (
            <span title={props.description} className="setting-description clamp-2">
              {props.description}
            </span>
          )}
        </span>
        <input
          type="checkbox"
          role="switch"
          className="switch"
          aria-label={props.name}
          checked={props.on}
          disabled={set.isPending}
          onChange={(e) =>
            set.mutate(
              {
                project_id: props.projectId,
                name: props.name,
                on: e.target.checked,
                agent: props.agentKey,
              },
              { onSuccess: mark.begin() },
            )
          }
        />
      </label>
      {set.error && (
        <p role="alert" style={{ margin: 0 }}>
          {set.error.message}
        </p>
      )}
    </li>
  )
}
