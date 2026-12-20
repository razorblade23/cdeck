/** The MCP servers of the Workflow file (ADR-0058), defined in its settings as Grants are. */
import { useId, useState } from 'react'
import {
  addEnv,
  addMcpServer,
  mcpServerNameProblem,
  type McpServer,
  type Section,
  removeMcpServer,
  renameMcpServer,
} from '../workflows/settings'
import { removeItem } from '../workflows/fieldEdits'
import { whyNotEditable } from '../workflows/yamlEdit'
import { ChoicesField } from './ChoiceFields'
import { ErrorAt, FieldProblem, ListField, type Source, TextField } from './Fields'
import { useFieldEdits, useNameField } from './useFieldEdits'

type Props = {
  source: Source
  servers: Section<McpServer[]>
  /** The names of the Grants the file defines, which a server may take. */
  grants: string[]
}

export function McpServersSettings({ source, servers, grants }: Props) {
  return (
    <>
      <h3>MCP servers</h3>
      <p className="muted">
        A server an Agent step may take, run by cdeck in its Sandbox. Tick it on the Step; saving a
        file that adds one or widens one asks you to confirm.
      </p>
      <ErrorAt source={source} path={['mcp_servers']} />
      {servers.reason === null ? (
        <Servers source={source} servers={servers.value} grants={grants} />
      ) : (
        <FieldProblem reason={servers.reason} />
      )}
    </>
  )
}

function Servers({
  source,
  servers,
  grants,
}: {
  source: Source
  servers: McpServer[]
  grants: string[]
}) {
  const names = servers.map((server) => server.name)
  const edits = useFieldEdits(source)
  const [added, setAdded] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const id = useId()
  return (
    <>
      {servers.map((server, index) => (
        <ServerFields
          key={`${servers.length} ${index}`}
          source={source}
          server={server}
          names={names}
          grants={grants}
        />
      ))}
      <form
        className="run-stack"
        onSubmit={(e) => {
          e.preventDefault()
          const found = mcpServerNameProblem(added, names)
          setProblem(found)
          if (found === null && edits.make(addMcpServer(added))) setAdded('')
        }}
      >
        <label htmlFor={id}>New MCP server&apos;s name</label>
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
          <button disabled={source.readOnly || added === ''}>Add MCP server</button>
        </div>
        <FieldProblem reason={problem ?? edits.reason} />
      </form>
    </>
  )
}

function ServerFields({
  source,
  server,
  names,
  grants,
}: {
  source: Source
  server: McpServer
  names: string[]
  grants: string[]
}) {
  const edits = useFieldEdits(source)
  const path = ['mcp_servers', server.name]
  return (
    <fieldset className="side-panel-grant">
      <legend>
        <code>{server.name}</code>
      </legend>
      <ServerName source={source} name={server.name} names={names} />
      <ListField
        source={source}
        path={[...path, 'command']}
        label="Command"
        item="Argument"
        values={server.command}
      />
      <Env source={source} server={server} />
      <ChoicesField
        source={source}
        path={[...path, 'grants']}
        label="Grants of the server"
        options={grants}
        chosen={server.grants}
        empty="The file defines no Grants."
      />
      <ListField
        source={source}
        path={[...path, 'tools']}
        label="Tools"
        item="Tool"
        values={server.tools}
        optional
      />
      <small className="muted">Without tools, the Step gets all of the server&apos;s.</small>
      <button
        type="button"
        disabled={source.readOnly}
        onClick={() => edits.make(removeMcpServer(server.name, names.length))}
      >
        Remove MCP server {server.name}
      </button>
      <ErrorAt source={source} path={path} />
      <FieldProblem reason={edits.reason} />
    </fieldset>
  )
}

function ServerName({ source, name, names }: { source: Source; name: string; names: string[] }) {
  const id = useId()
  const field = useNameField(
    source,
    name,
    (_, from, to) =>
      mcpServerNameProblem(
        to,
        names.filter((other) => other !== name),
      ) ?? [renameMcpServer(from, to)],
  )
  const blocked = whyNotEditable(source.text, ['mcp_servers', name])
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

/** The literal values a server is given. They are not secret. */
function Env({ source, server }: { source: Source; server: McpServer }) {
  const edits = useFieldEdits(source)
  const at = ['mcp_servers', server.name, 'env']
  const [added, setAdded] = useState('')
  const id = useId()
  const taken = server.env.some((entry) => entry.key === added)
  return (
    <fieldset className="side-panel-list">
      <legend>Environment</legend>
      <small className="muted">Literal values, not secret. No real credential reaches a Run.</small>
      {server.env.map((entry) => (
        <div key={entry.key} className="side-panel-item">
          <TextField
            source={source}
            path={[...at, entry.key]}
            label={entry.key}
            value={entry.value}
          />
          <button
            type="button"
            aria-label={`Remove ${entry.key}`}
            disabled={source.readOnly || whyNotEditable(source.text, at) !== null}
            onClick={() => edits.make(removeItem(at, entry.key, server.env.length, true))}
          >
            ✕
          </button>
        </div>
      ))}
      <label htmlFor={id}>New variable&apos;s name</label>
      <div className="side-panel-item">
        <input
          id={id}
          type="text"
          autoCapitalize="off"
          autoCorrect="off"
          value={added}
          readOnly={source.readOnly}
          onChange={(e) => setAdded(e.target.value)}
        />
        <button
          type="button"
          disabled={source.readOnly || added === '' || taken}
          onClick={() => {
            if (edits.make(addEnv(server.name, added))) setAdded('')
          }}
        >
          Add variable
        </button>
      </div>
      <FieldProblem reason={taken ? `There is already \`${added}\`.` : edits.reason} />
    </fieldset>
  )
}
