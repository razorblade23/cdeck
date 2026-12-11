import assert from 'node:assert/strict'
import { test } from 'node:test'
import { agentName, defaultAgent, UNKNOWN_AGENT_NAME } from './agents.ts'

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
