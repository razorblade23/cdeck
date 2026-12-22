/** The Workflow's own settings and its Grants, opened to be edited. */
import { useId, useState } from 'react'
import { useProjects } from '../projects/api'
import {
  addGrant,
  addTrigger,
  type Grant,
  grantNameProblem,
  grantServerWarnings,
  type McpServer,
  minutesEdit,
  readSettings,
  removeGrant,
  removeTrigger,
  renameGrant,
} from '../workflows/settings'
import { fileVersion, setVersion, version1Warning, VERSIONS } from '../workflows/guardEdits'
import { whyNotEditable } from '../workflows/yamlEdit'
import { ChoicesField, FlagField } from './ChoiceFields'
import { FileAgentField } from './FileAgentField'
import { ErrorAt, FieldProblem, ListField, NumberField, type Source, TextField } from './Fields'
import { McpServersSettings } from './McpServersSettings'
import { SidePanel } from './SidePanel'
import { useControl, useFieldEdits, useNameField } from './useFieldEdits'
import { VariablesField } from './VariablesField'

export function SettingsPanel({ source, onClose }: { source: Source; onClose: () => void }) {
  const { name, description, agent, projects, trigger, grants, mcpServers } = readSettings(
    source.text,
  )
  const known = useProjects().data?.map((project) => project.name) ?? []
  const edits = useFieldEdits(source)

  return (
    <SidePanel title="Workflow settings" onClose={onClose}>
      <div className="run-stack">
        <VersionField source={source} />
        {name.reason === null ? (
          <TextField source={source} path={['name']} label="Name" value={name.value} optional />
        ) : (
          <FieldProblem reason={name.reason} />
        )}
        {description.reason === null ? (
          <TextField
            source={source}
            path={['description']}
            label="Description"
            value={description.value}
            optional
            multiline
          />
        ) : (
          <FieldProblem reason={description.reason} />
        )}
        {agent.reason === null ? (
          <FileAgentField source={source} value={agent.value} />
        ) : (
          <FieldProblem reason={agent.reason} />
        )}
        {projects.reason === null ? (
          <ChoicesField
            source={source}
            path={['projects']}
            label="Projects"
            options={known}
            chosen={projects.value}
          />
        ) : (
          <FieldProblem reason={projects.reason} />
        )}

        <h3>Trigger</h3>
        <p className="muted">
          Begins a Run when you add this Label to a Task in cdeck. A Label added on GitHub, or set
          by an Agent or a Workflow, never does.
        </p>
        {trigger.reason !== null ? (
          <FieldProblem reason={trigger.reason} />
        ) : trigger.value ? (
          <>
            <TextField
              source={source}
              path={['trigger', 'label']}
              label="Label"
              value={trigger.value.label}
            />
            <FlagField
              source={source}
              path={['trigger', 'enabled']}
              label="Enabled"
              checked={trigger.value.enabled}
              standard
            />
            <button
              type="button"
              disabled={source.readOnly}
              onClick={() => edits.make(removeTrigger())}
            >
              Remove Trigger
            </button>
          </>
        ) : (
          <button
            type="button"
            disabled={source.readOnly}
            onClick={() => edits.make(addTrigger())}
          >
            Add Trigger
          </button>
        )}
        <ErrorAt source={source} path={['trigger']} />
        <FieldProblem reason={edits.reason} />

        <h3>Grants</h3>
        <ErrorAt source={source} path={['grants']} />
        {grants.reason === null ? (
          <Grants source={source} grants={grants.value} servers={mcpServers.value} />
        ) : (
          <FieldProblem reason={grants.reason} />
        )}

        <McpServersSettings
          source={source}
          servers={mcpServers}
          grants={grants.value}
        />
      </div>
    </SidePanel>
  )
}

function Grants({
  source,
  grants,
  servers,
}: {
  source: Source
  grants: Grant[]
  /** The file's MCP servers, or null where they can't be read. */
  servers: McpServer[] | null
}) {
  const names = grants.map((grant) => grant.name)
  const edits = useFieldEdits(source)
  const [added, setAdded] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const id = useId()

  return (
    <>
      {grants.map((grant, index) => (
        // By place, so that renaming one doesn't replace the fields you are about to tap.
        <GrantFields
          key={`${grants.length} ${index}`}
          source={source}
          grant={grant}
          names={names}
          servers={servers}
        />
      ))}
      <form
        className="run-stack"
        onSubmit={(e) => {
          e.preventDefault()
          const found = grantNameProblem(added, names)
          setProblem(found)
          if (found === null && edits.make(addGrant(added))) setAdded('')
        }}
      >
        <label htmlFor={id}>New Grant's name</label>
        <div className="side-panel-item">
          <input
            id={id}
            type="text"
            autoCapitalize="off"
            autoCorrect="off"
            value={added}
            readOnly={source.readOnly}
            onChange={(e) => {
              setAdded(e.target.value)
              setProblem(null)
            }}
          />
          <button disabled={source.readOnly || added === ''}>Add Grant</button>
        </div>
        <FieldProblem reason={problem ?? edits.reason} />
      </form>
    </>
  )
}

function GrantFields({
  source,
  grant,
  names,
  servers,
}: {
  source: Source
  grant: Grant
  names: string[]
  servers: McpServer[] | null
}) {
  const edits = useFieldEdits(source)
  const path = ['grants', grant.name]
  const warnings = grantServerWarnings(grant, servers)
  return (
    <fieldset className="side-panel-grant">
      <legend>
        <code>{grant.name}</code>
      </legend>
      <GrantName source={source} name={grant.name} names={names} />
      <ListField
        source={source}
        path={[...path, 'domains']}
        label="Domains"
        item="Domain"
        values={grant.domains}
        optional
      />
      <ListField
        source={source}
        path={[...path, 'read']}
        label="Read paths"
        item="Read path"
        values={grant.read}
        optional
      />
      <VariablesField
        source={source}
        path={[...path, 'caches']}
        label="Caches"
        hint="Folders in the step's private cache, for tools that need their own variable, such as CARGO_HOME. npm and uv need none."
        entries={grant.caches}
      />
      <FieldProblem reason={warnings.caches ?? null} />
      <FlagField
        source={source}
        path={[...path, 'web_tools']}
        label="Web tools"
        checked={grant.webTools}
        standard={false}
      />
      <FieldProblem reason={warnings.web_tools ?? null} />
      <FlagField
        source={source}
        path={[...path, 'unix_sockets']}
        label="Unix sockets"
        checked={grant.unixSockets}
        standard={false}
      />
      <NumberField
        source={source}
        path={[...path, 'command_minutes']}
        label="Command timeout (minutes)"
        value={grant.commandMinutes}
        edit={(typed) => minutesEdit([...path, 'command_minutes'], typed)}
        refusal="Not a number, so not in the file."
        keep
      />
      <FieldProblem reason={warnings.command_minutes ?? null} />
      <button
        type="button"
        disabled={source.readOnly}
        onClick={() => edits.make(removeGrant(grant.name, names.length))}
      >
        Remove Grant {grant.name}
      </button>
      <ErrorAt source={source} path={path} />
      <FieldProblem reason={edits.reason} />
    </fieldset>
  )
}

/** A Grant's name, which is written as you type it. */
function GrantName({ source, name, names }: { source: Source; name: string; names: string[] }) {
  const id = useId()
  const field = useNameField(
    source,
    name,
    (_, from, to) =>
      grantNameProblem(
        to,
        names.filter((other) => other !== name),
      ) ?? [renameGrant(from, to)],
  )
  const blocked = whyNotEditable(source.text, ['grants', name])

  return (
    <div className="run-stack">
      <label htmlFor={id}>Name</label>
      <input
        id={id}
        type="text"
        autoCapitalize="off"
        autoCorrect="off"
        value={field.value}
        readOnly={source.readOnly || blocked !== null}
        onChange={(e) => field.type(e.target.value)}
        onBlur={field.done}
      />
      <small className="muted">Steps that name it are not changed.</small>
      <FieldProblem reason={blocked ?? field.reason} />
    </div>
  )
}

/** The file's version: 2 admits Guards and Repeat steps, which a version 1 file refuses. */
function VersionField({ source }: { source: Source }) {
  const id = useId()
  const { edits, disabled, problem } = useControl(source, ['version'])
  const version = fileVersion(source.text)
  const warning = version === '1' ? version1Warning(source.text) : null
  return (
    <div className="run-stack">
      <label htmlFor={id}>Version</label>
      <select
        id={id}
        value={version ?? ''}
        disabled={disabled}
        onChange={(e) => edits.make(setVersion(e.target.value))}
      >
        {version === null && <option value="">Not 1 or 2</option>}
        {VERSIONS.map((one) => (
          <option key={one} value={one}>
            {one}
          </option>
        ))}
      </select>
      <small className="muted">Version 2 admits Guards and Repeat steps. A version 1 file has neither.</small>
      {warning && <small className="warning">{warning}</small>}
      <ErrorAt source={source} path={['version']} />
      <FieldProblem reason={problem} />
    </div>
  )
}
