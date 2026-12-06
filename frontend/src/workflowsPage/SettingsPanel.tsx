/** The Workflow's own settings and its Grants, opened to be edited. */
import { useId, useState } from 'react'
import { useProjects } from '../projects/api'
import {
  addGrant,
  addTrigger,
  type Grant,
  grantNameProblem,
  minutesEdit,
  readSettings,
  removeGrant,
  removeTrigger,
  renameGrant,
} from '../workflows/settings'
import { type Path, whyNotEditable } from '../workflows/yamlEdit'
import { ChoicesField, FlagField } from './choiceFields'
import { ErrorAt, FieldProblem, ListField, type Source, TextField } from './fields'
import { SidePanel } from './SidePanel'
import { useFieldEdits } from './useFieldEdits'

export function SettingsPanel({ source, onClose }: { source: Source; onClose: () => void }) {
  const { name, description, projects, trigger, grants } = readSettings(source.text)
  const known = useProjects().data?.map((project) => project.name) ?? []
  const edits = useFieldEdits(source)

  return (
    <SidePanel title="Workflow settings" onClose={onClose}>
      <div className="run-stack">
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
          <Grants source={source} grants={grants.value} />
        ) : (
          <FieldProblem reason={grants.reason} />
        )}
      </div>
    </SidePanel>
  )
}

function Grants({ source, grants }: { source: Source; grants: Grant[] }) {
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
}: {
  source: Source
  grant: Grant
  names: string[]
}) {
  const edits = useFieldEdits(source)
  const path = ['grants', grant.name]
  return (
    <fieldset className="side-panel-grant">
      <legend>
        <code>{grant.name}</code>
      </legend>
      <GrantName key={grant.name} source={source} name={grant.name} names={names} />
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
      <FlagField
        source={source}
        path={[...path, 'web_tools']}
        label="Web tools"
        checked={grant.webTools}
        standard={false}
      />
      <FlagField
        source={source}
        path={[...path, 'unix_sockets']}
        label="Unix sockets"
        checked={grant.unixSockets}
        standard={false}
      />
      <MinutesField
        source={source}
        path={[...path, 'command_minutes']}
        label="Command timeout (minutes)"
        value={grant.commandMinutes}
      />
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

/** A Grant is renamed once you leave the field or press Enter, not at every keystroke. */
function GrantName({ source, name, names }: { source: Source; name: string; names: string[] }) {
  const id = useId()
  const edits = useFieldEdits(source)
  const [draft, setDraft] = useState(name)
  const [problem, setProblem] = useState<string | null>(null)
  const blocked = whyNotEditable(source.text, ['grants', name])

  const rename = () => {
    const found =
      draft === name
        ? null
        : grantNameProblem(
            draft,
            names.filter((other) => other !== name),
          )
    setProblem(found)
    if (found === null && draft !== name) edits.make(renameGrant(name, draft))
  }

  return (
    <div className="run-stack">
      <label htmlFor={id}>Name</label>
      <input
        id={id}
        type="text"
        autoCapitalize="off"
        autoCorrect="off"
        value={draft}
        readOnly={source.readOnly || blocked !== null}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={rename}
        onKeyDown={(e) => {
          if (e.key === 'Enter') rename()
        }}
      />
      <small className="muted">Steps that name it are not changed.</small>
      <FieldProblem reason={blocked ?? problem ?? edits.reason} />
    </div>
  )
}

/** A number of the file. What isn't one yet stays in the field and out of the file. */
function MinutesField({
  source,
  path,
  label,
  value,
}: {
  source: Source
  path: Path
  label: string
  value: string | null
}) {
  const id = useId()
  const edits = useFieldEdits(source)
  // What you have typed, while it may differ from what the file says, as `1.` does.
  const [draft, setDraft] = useState<string | null>(null)
  const blocked = whyNotEditable(source.text, path)
  const unwritten = draft !== null && minutesEdit(path, draft) === null

  return (
    <div className="run-stack">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="text"
        inputMode="decimal"
        value={draft ?? value ?? ''}
        readOnly={source.readOnly || blocked !== null}
        onChange={(e) => {
          setDraft(e.target.value)
          const edit = minutesEdit(path, e.target.value)
          if (edit) edits.type(edit)
        }}
        onBlur={() => {
          if (!unwritten) setDraft(null)
          edits.done()
        }}
      />
      <ErrorAt source={source} path={path} />
      <FieldProblem
        reason={blocked ?? (unwritten ? 'Not a number, so not in the file.' : edits.reason)}
      />
    </div>
  )
}
