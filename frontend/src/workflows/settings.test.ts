import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { addItem, removeItem, setText, chooseItem } from './fieldEdits.ts'
import {
  addVariable,
  addGrant,
  addMcpServer,
  addTrigger,
  flagEdit,
  grantNameProblem,
  minutesEdit,
  readSettings,
  mcpServerNameProblem,
  removeGrant,
  removeMcpServer,
  removeTrigger,
  renameGrant,
  renameMcpServer,
  setFileAgent,
} from './settings.ts'
import { type Edit, editYaml, whyNotEditable } from './yamlEdit.ts'

const triage = readFileSync(
  new URL('./fixtures/pipeline.yaml', import.meta.url),
  'utf8',
)

const edited = (text: string, ...edits: Edit[]): string => {
  const result = editYaml(text, ...edits)
  assert.equal(result.reason, null)
  return result.text!
}

/** The reference file with one stretch of it, found once, written otherwise. */
const triageWith = (written: string, instead: string): string => {
  assert.equal(triage.split(written).length, 2, `once in the file: ${written}`)
  return triage.replace(written, () => instead)
}

test('a new top-level key goes where the format has it, not after the Steps', () => {
  assert.equal(
    edited(triage, { op: 'set', path: ['trigger'], value: { label: 'x' } }),
    triageWith('projects: [cdeck]\n', 'projects: [cdeck]\ntrigger:\n  label: x\n'),
  )
  const bare = 'version: 1 # the format\nprojects: [a]\n\n# What it does.\nsteps: []\n'
  assert.equal(
    edited(bare, { op: 'set', path: ['name'], value: 'N' }),
    'version: 1 # the format\nname: N\nprojects: [a]\n\n# What it does.\nsteps: []\n',
  )
  assert.equal(
    edited(bare, { op: 'set', path: ['grants', 'g'], value: {} }),
    'version: 1 # the format\nprojects: [a]\ngrants:\n  g: {}\n\n# What it does.\nsteps: []\n',
  )
  // With nothing before it, it goes above what comes after it.
  assert.equal(
    edited('projects: [a]\nsteps: []\n', { op: 'set', path: ['name'], value: 'N' }),
    'name: N\nprojects: [a]\nsteps: []\n',
  )
  assert.equal(
    edited('{version: 1, steps: []}\n', { op: 'set', path: ['name'], value: 'N' }),
    '{version: 1, name: N, steps: []}\n',
  )
  // A key the format doesn't have goes last.
  assert.equal(edited('a: 1\n', { op: 'set', path: ['b'], value: 2 }), 'a: 1\nb: 2\n')
})

test("the reference Workflow's settings are read", () => {
  const settings = readSettings(triage)
  assert.equal(settings.name.value, 'triage')
  assert.match(settings.description.value!, /^Triage the Issue with \/triage.*notifies you\.$/)
  assert.deepEqual(settings.projects.value, ['cdeck'])
  assert.deepEqual(settings.trigger, { value: null, reason: null })
  assert.deepEqual(
    readSettings('trigger: { label: go, enabled: false }\n').trigger.value,
    { label: 'go', enabled: false },
  )
  assert.deepEqual(readSettings('trigger: { label: go }\n').trigger.value, {
    label: 'go',
    enabled: true,
  })
  const none = readSettings('steps: []\n')
  assert.deepEqual(
    [none.name.value, none.description.value, none.projects.value],
    [null, null, []],
  )
})

test('a setting that is not the shape it should be is left to the YAML view', () => {
  const settings = readSettings(
    'name: [a]\ndescription: {}\nprojects: cdeck\ntrigger: go\nsteps: []\n',
  )
  for (const section of [settings.name, settings.description, settings.projects, settings.trigger]) {
    assert.equal(section.value, null)
    assert.match(section.reason!, /YAML view/)
  }
  assert.match(readSettings('trigger: { label: a, enabled: yes }\n').trigger.reason!, /enabled/)
  assert.match(readSettings('a: [\n').name.reason!, /YAML view/)
})

test('the name and description are edited, the folded block staying folded', () => {
  assert.equal(
    edited(triage, setText(['name'], 'sort', true)),
    triageWith('name: triage\n', 'name: sort\n'),
  )
  const changed = edited(triage, setText(['description'], 'Sorts Issues.', true))
  assert.equal(
    changed,
    triage.replace(/description: >-\n(  .*\n)+/, 'description: >-\n  Sorts Issues.\n'),
  )
  assert.equal(
    edited(triage, setText(['name'], '', true)),
    triageWith('name: triage\n', ''),
  )
})

test('Projects are chosen and given up', () => {
  const path = ['projects']
  const added = edited(triage, ...chooseItem(path, ['cdeck'], 'other', true))
  assert.equal(added, triageWith('projects: [cdeck]', 'projects: [cdeck, other]'))
  assert.equal(edited(added, ...chooseItem(path, ['cdeck', 'other'], 'other', false)), triage)
  // Projects are required, so their list is left, empty, for the file's check to speak of.
  assert.equal(
    edited(triage, ...chooseItem(path, ['cdeck'], 'cdeck', false)),
    triageWith('projects: [cdeck]', 'projects: []'),
  )
})

test('a Trigger is added, switched off and on, and removed', () => {
  const added = edited(triage, addTrigger())
  assert.equal(
    added,
    triageWith('projects: [cdeck]\n', 'projects: [cdeck]\ntrigger:\n  label: ""\n'),
  )
  const labelled = edited(added, setText(['trigger', 'label'], 'needs-triage', false))
  const off = edited(labelled, flagEdit(['trigger', 'enabled'], false, true))
  assert.equal(
    off,
    triageWith(
      'projects: [cdeck]\n',
      'projects: [cdeck]\ntrigger:\n  label: "needs-triage"\n  enabled: false\n',
    ),
  )
  assert.equal(edited(off, flagEdit(['trigger', 'enabled'], true, true)), labelled)
  assert.equal(edited(labelled, removeTrigger()), triage)
})

test("the reference Workflow's Grants are read", () => {
  assert.deepEqual(readSettings(triage).grants.value, [
    {
      name: 'python',
      domains: ['pypi.org', 'files.pythonhosted.org'],
      read: ['~/.local/bin', '~/.local/share/uv/python'],
      caches: [],
      webTools: false,
      unixSockets: false,
      commandMinutes: null,
    },
    {
      name: 'node',
      domains: ['registry.npmjs.org'],
      read: ['~/.nvm/versions/node/v24.11.0'],
      caches: [],
      webTools: false,
      unixSockets: false,
      commandMinutes: null,
    },
    {
      name: 'tests',
      domains: [],
      read: [],
      caches: [],
      webTools: false,
      unixSockets: true,
      commandMinutes: '15',
    },
  ])
  assert.deepEqual(readSettings('steps: []\n').grants.value, [])
  for (const grants of ['[a]', '{ a: 1 }', '{ a: { domains: x } }', '{ a: { web_tools: 1 } }', '{ a: { caches: [x] } }']) {
    assert.match(readSettings(`grants: ${grants}\n`).grants.reason!, /YAML view/, grants)
  }
})

test("a Grant's lists, switches and timeout are edited", () => {
  const domains = ['grants', 'node', 'domains']
  assert.equal(
    edited(triage, addItem(domains), setText([...domains, 1], 'nodejs.org', false)),
    triageWith('[registry.npmjs.org]', '[registry.npmjs.org, "nodejs.org"]'),
  )
  assert.equal(
    edited(triage, removeItem(domains, 0, 1, true)),
    triageWith('    domains: [registry.npmjs.org]\n', ''),
  )
  assert.equal(
    edited(triage, flagEdit(['grants', 'tests', 'web_tools'], true, false)),
    triageWith('command_minutes: 15\n', 'command_minutes: 15\n    web_tools: true\n'),
  )
  assert.equal(
    edited(triage, flagEdit(['grants', 'tests', 'unix_sockets'], false, false)),
    triageWith('    unix_sockets: true\n', ''),
  )
  const minutes = ['grants', 'tests', 'command_minutes']
  assert.equal(
    edited(triage, minutesEdit(minutes, '2.5')!),
    triageWith('command_minutes: 15', 'command_minutes: 2.5'),
  )
  assert.equal(
    edited(triage, minutesEdit(minutes, '')!),
    triageWith('    command_minutes: 15\n', ''),
  )
  assert.equal(minutesEdit(minutes, 'soon'), null)
  assert.equal(minutesEdit(minutes, '0.0000001'), null)
})

test("a Grant's caches are read, added, changed and removed", () => {
  const text = [
    'grants:',
    '  rust:',
    '    caches:',
    '      # where cargo keeps what it fetches',
    '      CARGO_HOME: cargo',
    '      RUSTUP_HOME: toolchains/rustup',
    '  golang: {}',
    'steps: []',
    '',
  ].join('\n')
  const read = readSettings(text).grants.value!
  assert.deepEqual(read[0].caches, [
    { key: 'CARGO_HOME', value: 'cargo' },
    { key: 'RUSTUP_HOME', value: 'toolchains/rustup' },
  ])
  assert.deepEqual(read[1].caches, [])

  const rust = ['grants', 'rust', 'caches']
  const golang = ['grants', 'golang', 'caches']
  const added = edited(text, addVariable(golang, 'GOPATH'))
  assert.equal(added, text.replace('golang: {}', 'golang: { caches: { GOPATH: "" } }'))
  assert.deepEqual(readSettings(added).grants.value![1].caches, [{ key: 'GOPATH', value: '' }])
  const changed = edited(text, setText([...rust, 'CARGO_HOME'], 'crates', false))
  assert.equal(readSettings(changed).grants.value![0].caches[0].value, 'crates')
  assert.match(changed, /# where cargo keeps what it fetches/)

  const one = edited(text, removeItem(rust, 'RUSTUP_HOME', 2, true))
  assert.equal(one, text.replace('      RUSTUP_HOME: toolchains/rustup\n', ''))
  const none = edited(one, removeItem(rust, 'CARGO_HOME', 1, true))
  assert.doesNotMatch(none, /caches/)
  assert.deepEqual(readSettings(none).grants.value![0].caches, [])
})

test('a Grant is defined, and given what it widens', () => {
  const added = edited(triage, addGrant('docs'))
  assert.equal(
    added,
    triageWith('command_minutes: 15\n', 'command_minutes: 15\n  docs: {}\n'),
  )
  assert.equal(
    edited(added, addItem(['grants', 'docs', 'domains'])),
    added.replace('docs: {}', 'docs: { domains: [""] }'),
  )
  // The first Grant of a file stands before its Steps.
  assert.equal(
    edited('version: 1\nprojects: [a]\nsteps: []\n', addGrant('g')),
    'version: 1\nprojects: [a]\ngrants:\n  g: {}\nsteps: []\n',
  )
})

test('a Grant is renamed or removed, the Steps naming it left as they are', () => {
  assert.equal(
    edited(triage, renameGrant('python', 'py')),
    triageWith('  python:\n', '  py:\n'),
  )
  assert.equal(editYaml(triage, renameGrant('python', 'node')).text, null)
  assert.equal(
    edited(triage, removeGrant('python', 3)),
    triageWith(
      '  python:\n    domains: [pypi.org, files.pythonhosted.org]\n' +
        '    read: [~/.local/bin, ~/.local/share/uv/python]\n',
      '',
    ),
  )
  // The comment above a Grant stays.
  assert.equal(
    edited(triage, removeGrant('node', 3)),
    triageWith(
      '  node:\n    domains: [registry.npmjs.org]\n    read: [~/.nvm/versions/node/v24.11.0]\n',
      '',
    ),
  )
  // The last takes `grants` with it.
  assert.equal(
    edited('a: 1\ngrants:\n  # keep\n  g: {}\nsteps: []\n', removeGrant('g', 1)),
    'a: 1\n# keep\nsteps: []\n',
  )
})

test('a Grant needs a name the format allows, not taken', () => {
  assert.equal(grantNameProblem('node-2_b', ['node']), null)
  assert.match(grantNameProblem('', [])!, /begins with a letter/)
  assert.match(grantNameProblem('2a', [])!, /begins with a letter/)
  assert.match(grantNameProblem('a b', [])!, /begins with a letter/)
  assert.match(grantNameProblem('node', ['node'])!, /already a Grant/)
})

test('what an anchor or alias has a part in is left to the YAML view', () => {
  const text =
    'projects: &p [a]\ngrants:\n  one: &g\n    domains: [x]\n  two: *g\nsteps: []\n'
  assert.deepEqual(readSettings(text).grants.value![1].domains, ['x'])
  for (const edit of [
    ...chooseItem(['projects'], ['a'], 'b', true),
    removeGrant('one', 2),
    addItem(['grants', 'two', 'domains']),
  ]) {
    assert.match(editYaml(text, edit).reason!, /anchor/)
  }
  assert.match(whyNotEditable(text, ['grants', 'two', 'domains'])!, /anchor/)
})

const SERVERS = `grants:
  net: {}
mcp_servers:
  # the Kodi one
  kodi:
    command: [sh, -c, 'exec kodi-mcp']
    env: {KODI_URL: "http://172.30.0.21:8080", N: 3}
    grants: [net]
    tools: [status, rpc]
  bare: { command: [x] }
steps: []
`

test("the file's MCP servers are read", () => {
  const { value } = readSettings(SERVERS).mcpServers
  assert.deepEqual(value, [
    {
      name: 'kodi',
      command: ['sh', '-c', 'exec kodi-mcp'],
      env: [
        { key: 'KODI_URL', value: 'http://172.30.0.21:8080' },
        { key: 'N', value: '3' },
      ],
      grants: ['net'],
      tools: ['status', 'rpc'],
    },
    { name: 'bare', command: ['x'], env: [], grants: [], tools: [] },
  ])
  assert.deepEqual(readSettings(triage).mcpServers.value, [])
  assert.match(
    readSettings('mcp_servers: [a]\n').mcpServers.reason!,
    /`mcp_servers` is not a mapping, so edit it in the YAML view/,
  )
})

test('an MCP server is defined after the Grants and before the Steps', () => {
  assert.equal(
    edited('version: 1\ngrants:\n  g: {}\nsteps: []\n', addMcpServer('k')),
    'version: 1\ngrants:\n  g: {}\nmcp_servers:\n  k:\n    command: [""]\nsteps: []\n',
  )
  const added = edited(SERVERS, addMcpServer('new'))
  assert.match(added, /  bare: \{ command: \[x\] \}\n  new:\n    command: \[""\]\nsteps/)
  assert.match(mcpServerNameProblem('a b', [])!, /begins with a letter/)
  assert.match(mcpServerNameProblem('kodi', ['kodi'])!, /already an MCP server/)
  assert.equal(mcpServerNameProblem('kodi-2', ['kodi']), null)
})

test('an MCP server is renamed or removed, its comment and the Steps naming it left', () => {
  assert.equal(edited(SERVERS, renameMcpServer('kodi', 'tv')), SERVERS.replace('  kodi:', '  tv:'))
  assert.equal(editYaml(SERVERS, renameMcpServer('kodi', 'bare')).text, null)
  assert.equal(
    edited(SERVERS, removeMcpServer('bare', 2)),
    SERVERS.replace('  bare: { command: [x] }\n', ''),
  )
  assert.equal(
    edited('a: 1\nmcp_servers:\n  # keep\n  k: {}\nsteps: []\n', removeMcpServer('k', 1)),
    'a: 1\n# keep\nsteps: []\n',
  )
})

test("an MCP server's command, env, Grants and tools are edited, comments kept", () => {
  const kodi = ['mcp_servers', 'kodi']
  assert.equal(
    edited(SERVERS, setText([...kodi, 'command', 2], 'exec other', false)),
    SERVERS.replace('exec kodi-mcp', 'exec other'),
  )
  assert.equal(
    edited(SERVERS, ...chooseItem([...kodi, 'grants'], ['net'], 'other', true)),
    SERVERS.replace('grants: [net]\n    tools', 'grants: [net, other]\n    tools'),
  )
  assert.equal(
    edited(SERVERS, addVariable([...kodi, 'env'], 'A')),
    SERVERS.replace('N: 3}', 'N: 3, A: ""}'),
  )
  assert.equal(
    edited(SERVERS, addVariable(['mcp_servers', 'bare', 'env'], 'A')),
    SERVERS.replace('{ command: [x] }', '{ command: [x], env: { A: "" } }'),
  )
  assert.equal(
    edited(SERVERS, removeItem([...kodi, 'env'], 'N', 2, true)),
    SERVERS.replace(', N: 3', ''),
  )
  assert.equal(
    edited(SERVERS, { op: 'rename', path: [...kodi, 'env', 'N'], to: 'M' }),
    SERVERS.replace('N: 3', 'M: 3'),
  )
})

test('an MCP server that an anchor has a part in is left to the YAML view', () => {
  const text = 'mcp_servers:\n  one: &s\n    command: [a]\n  two: *s\nsteps: []\n'
  assert.equal(readSettings(text).mcpServers.value![1].command[0], 'a')
  for (const edit of [removeMcpServer('one', 2), addItem(['mcp_servers', 'two', 'tools'])]) {
    assert.match(editYaml(text, edit).reason!, /anchor/)
  }
  assert.match(whyNotEditable(text, ['mcp_servers', 'two', 'command'])!, /anchor/)
})

test('the file-level agent is read, and absent is not an error', () => {
  assert.equal(readSettings('agent: codex\nsteps: []\n').agent.value, 'codex')
  assert.equal(readSettings('steps: []\n').agent.value, null)
  assert.match(readSettings('agent: [a]\nsteps: []\n').agent.reason!, /agent/)
})

test('choosing the file agent writes `agent:` after the description, comments kept', () => {
  const bare = 'version: 1\n# Who it is for.\nname: N # shown\nprojects: [a]\nsteps: []\n'
  const codex = edited(bare, setFileAgent('codex'))
  assert.equal(
    codex,
    'version: 1\n# Who it is for.\nname: N # shown\nagent: codex\nprojects: [a]\nsteps: []\n',
  )
  const changed = edited(codex, setFileAgent('claude-code'))
  assert.equal(changed, codex.replace('codex', 'claude-code'))
  assert.equal(edited(changed, setFileAgent('')), bare)
})

test('the file agent is written in a triage file without touching its comments', () => {
  const written = edited(triage, setFileAgent('codex'))
  assert.equal(readSettings(written).agent.value, 'codex')
  assert.equal(edited(written, setFileAgent('')), triage)
})

test('an anchored file agent is refused with a pointer to the YAML view', () => {
  const text = 'agent: &a codex\nsteps: []\n'
  assert.match(whyNotEditable(text, ['agent'])!, /YAML view/)
  const result = editYaml(text, setFileAgent('claude-code'))
  assert.equal(result.text, null)
  assert.match(result.reason!, /YAML view/)
})
