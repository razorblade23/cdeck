---
# PROTOTYPE, throwaway (#208). Variant C: a Markdown document. Each `##` is a Step,
# its yaml block says what it is, and the prose under it is the prompt or comment.
version: 1
name: triage and implement
projects: [cdeck]
---

## triage

```yaml
agent: mattpocock-skills:triage
changes_files: false
allow:
  domains: [pypi.org, files.pythonhosted.org]
  read: [~/.local/bin, ~/.local/share/uv/python]
output:
  type: object
  required: [outcome, comment]
  properties:
    outcome: { enum: [ready_for_agent, needs_info, ready_for_human, wontfix, blocked] }
    comment: { type: string }
```

Triage the Issue below. Nobody can answer you during this run.
Change nothing on GitHub: return what you would have written.

{{ issue }}

## route

```yaml
when:
  - if: triage.outcome == "needs_info"
    go: ask
  - if: triage.outcome == "ready_for_agent"
    go: approve-brief
  - go: unhandled
```

## ask

```yaml
issue: { remove: [needs-triage], add: [needs-info] }
```

{{ triage.comment }}

## ask-notify

```yaml
notify: true
then: end
```

{{ task.title }}: triage has questions

## approve-brief

```yaml
issue: { remove: [needs-triage], add: [ready-for-agent] }
```

{{ triage.comment }}

## implement

```yaml
agent: mattpocock-skills:implement
allow:
  domains: [pypi.org, files.pythonhosted.org, registry.npmjs.org]
  read: [~/.local/bin, ~/.local/share/uv/python, ~/.nvm/versions/node/v24.11.0]
  unix_sockets: true
limits: { minutes: 60, usd: 10 }
output:
  type: object
  required: [outcome, summary]
  properties:
    outcome: { enum: [done, blocked] }
    summary: { type: string }
```

Implement the Issue below, following the agent brief.

{{ issue }}

## Agent brief

{{ triage.comment }}

## report

```yaml
notify: true
then: end
```

{{ task.title }}: implement {{ implement.outcome }}. {{ implement.summary }}

## unhandled

```yaml
notify: true
```

{{ task.title }}: triage says {{ triage.outcome }}, your call
