import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  agentName,
  agentNames,
  agentOf,
  conversationLabel,
  defaultAgent,
  installedAgents,
  UNKNOWN_AGENT_NAME,
} from './agents.ts'

const claude = {
  key: 'claude-code',
  display_name: 'Claude Code',
  newline_keys: ['Escape', 'Enter'],
  skill_prefix: '/',
  installed: true,
}
const codex = { ...claude, key: 'codex', display_name: 'Codex', newline_keys: ['C-j'], skill_prefix: '$' }

test('the default Agent is the one named by `default`', () => {
  assert.equal(defaultAgent({ default: 'codex', agents: [claude, codex] }), codex)
})

test('messages name the default Agent by its display name', () => {
  assert.equal(agentName({ default: 'codex', agents: [claude, codex] }), 'Codex')
})

test('an Agent not known yet is named generically', () => {
  assert.equal(agentName(undefined), UNKNOWN_AGENT_NAME)
  assert.equal(agentName({ default: 'gone', agents: [claude] }), UNKNOWN_AGENT_NAME)
})

test('a Session\'s own Agent is named, not the default', () => {
  const agents = { default: 'claude-code', agents: [claude, codex] }
  assert.equal(agentName(agents, 'codex'), 'Codex')
  assert.equal(agentOf(agents, 'codex'), codex)
  assert.equal(agentName(agents, null), 'Claude Code')
  assert.equal(agentName(agents, 'gone'), 'Claude Code')
})

test('only installed Agents are offered', () => {
  const gone = { ...codex, installed: false }
  assert.deepEqual(installedAgents({ default: 'claude-code', agents: [claude, gone] }), [claude])
  assert.deepEqual(installedAgents(undefined), [])
})

test('several Sessions share a name if their Agents do', () => {
  const agents = { default: 'claude-code', agents: [claude, codex] }
  assert.equal(agentNames(agents, ['codex', 'codex']), 'Codex')
  assert.equal(agentNames(agents, ['codex', 'claude-code']), 'the Agents')
})

test('a conversation is labelled with its own Agent, whatever the default is', () => {
  const agents = { default: 'claude-code', agents: [claude, codex] }
  assert.equal(conversationLabel(agents, 'codex'), 'Codex conversation')
})
