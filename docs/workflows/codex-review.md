# Codex as the main reviewer

In the shipped `small`, `trivial` and `breakdown` Workflows, Claude Code reviews its own kind of work.
With a Codex plan, you can have Codex find the faults instead, and an Opus step judge what it found.
Change your own copy of the file as below. Nothing else in it changes.

A step `find` runs Codex in the first Pass only. It returns one text, `report`, and asks nothing. `review`
keeps the only list of findings: in Pass 1 it marks what `find` reported, and from Pass 2 on it works
as before. In `breakdown`, `find` takes the place of `plain`, and `review` no longer runs the skill
`mattpocock-skills:code-review`.

You need Codex installed and logged in on the machine cdeck runs on. If Codex reaches your Plan limit
in `find`, Claude Code (Sonnet) does that review instead, once. Codex counts tokens, not dollars, and a
review of a large branch takes millions of them, so `find` allows 12,000,000.

`find` gets the `python` Grant, which is an example. Give it the Grants your review has, without any
that opens Unix sockets or sets a time for single commands: Codex can't have those.

## 1. Add `find`

### `small` and `trivial`

Paste this step inside `polish`, above the comment of `- id: review`:

```yaml
      # Codex reviews the whole branch, in Pass 1 only. It only reports: `review` judges it.
      - id: find
        type: agent
        notes: [spec, brief, decision, research, triage, plain]
        when: { value: polish.pass, in: [1] }
        changes_files: false
        agent: codex
        model: gpt-6.3-astra
        thinking: high
        keep_model: true
        grants: [python]
        limits: { minutes: 45, tokens: 12000000 }
        fallback: { agent: claude-code, model: sonnet, thinking: high }
        prompt: |
          Review the work on the branch you are on, and judge what you find. Change nothing. Nobody can answer
          you while you work. The work is the diff between the merge-base of this branch with the repository's
          default branch and HEAD. The spec is the text below; do not look for it in an issue tracker.

          Run one `cd` per command.

          Read `CLAUDE.md` and `AGENTS.md`, at the root and in each directory the change touches, and the
          documents they point to. Do this review yourself: run no review skill, even where these documents
          ask for one.

          # What to look at
          Look at all of these, and read the code around the diff, its callers and what else reads or writes
          the same data, not only the changed lines:
          1. Behaviour: inputs, states, orders of events, things that happen at the same time and failures
             halfway that give a wrong outcome.
          2. The spec, point by point: what is missing, partly done or done wrongly, and what was done that
             nobody asked for.
          3. Tests: behaviour the spec asks for that no test covers, and tests that would still pass if the
             code were wrong.
          4. Text the change made false, and the repository's written standards and glossary.

          Read the code behind every finding and give it a grade:
          - blocking: only one of these. Say which in `basis`.
            - wrong_behaviour: a concrete trigger, the path through code you opened, and a wrong outcome that
              reaches a user, an operator, data or a security boundary. The change causes it, worsens it or
              makes it newly reachable. Tracing it by reading is enough; "could" or "might" in any of the
              three is not. Lost data or a security hole blocks even if you could not reproduce it, as long as
              you can name how it would happen.
            - spec: a point of the spec that is not met. Quote it, and say what the code does instead.
            - test: a missing or empty test. Name a behaviour the spec asks for, and a wrong version of the
              code that would still pass.
            - unasked: something a user would notice that neither the Goal nor the criteria ask for, or that
              is named as out of scope. The fix is to remove it. Helpers, tests and documents that serve the
              Goal are fine.
            - rule: a broken rule of the repository whose own document says that breaking it blocks a merge.
              Quote the rule and name the changed line. Go by the rules as they were at the merge-base.
              Removing or weakening such a rule when the spec doesn't ask for it is blocking too.
            - secret: a secret or private data in the diff, always.
            The absence of a mechanism (a retry, a lock, a limit) is never a defect by itself: show what goes
            wrong without it.
          - tidy_up: any other true finding about the change that is cheap to fix and changes no behaviour,
            such as a document it made false, a documented standard not followed or a smell.
          - other: everything else.
          Give every finding one state, with a one-line reason:
          - open: a blocking finding or a tidy_up still to be fixed.
          - fixed: you opened the code and saw that it is.
          - rejected: false, something tooling already enforces, outside this work, or more than the Goal asks
            for. A true finding that is only worth naming is rejected too, with a reason that starts "Only
            listed".
          - deferred: wrong behaviour that meets the bar above but is older than the change. Set `older` to
            true. Never defer a blocking finding, unless the user's Answer to your own question did.
          If an open Task under "Open Tasks" already covers a deferred finding, put its number in
          `covered_by`. The user's words below come before the spec, and the latest wins. Where they clearly
          allow what a finding complains of, reject it and quote them. "Go with recommended" counts in full;
          silence allows nothing. Only where the finding is lost data, a security hole or a secret, and the
          question the user answered didn't mention it, ask again and name the consequence.

          # What to return
          Return one text, `report`, in place of a list: every finding, numbered, with its proposed grade,
          where it is, trigger, path, outcome and reason. Another review judges it after you. You can ask
          nothing and have no list of open Tasks: what you would ask, or put in `covered_by`, goes into
          the report.

          ## Task
          {{ task }}
          ## Agent brief
          {{ brief.brief }}
          ## What the user said during this Run
          {{ your_words }}
        output:
          type: object
          required: [report]
          properties:
            report: { type: string, description: "Every finding, numbered, with its proposed grade" }
```

In `trivial`, which writes no brief, delete the two lines `## Agent brief` and `{{ brief.brief }}`.

### `breakdown`

Your `plain` step has the prompt already. Replace its lines from `- id: plain` down to the line above
`prompt: |` with the lines from `- id: find` to the line above `prompt: |` in the step above.

## 2. Make `review` mark

In `small`, `trivial` and `breakdown`, `review` gets these keys in place of its own `model`, `thinking`,
`keep_model`, `grants` and `limits`. Keep your own Grants if they differ. Delete its `skill:` line if it
has one.

```yaml
        model: opus
        thinking: medium
        keep_model: true
        grants: [python]
        limits: { minutes: 30, usd: 5 }
```

In its prompt, replace everything from the line `# In Pass 1` up to the line `# From Pass 2 on` with:

```text
          # In Pass 1
          Another reviewer has reviewed the work on this branch. Decide what becomes of each of its findings,
          at the end. Its grades are that reviewer's proposal, not a ruling: you decide each one. Open the
          code behind every finding yourself, and grade it by what you find there. If one number holds several
          separate problems, make each a finding of its own. An item that only reports what was checked needs
          no entry. You need not review the work again. If you come upon a problem that is not on the list,
          add it. Run no review skill, even where the repository's documents ask for one.

```

Add this at the very end of the prompt. The reviewer isn't told which model wrote the list:

```text
          ## Another reviewer's findings
          Only Pass 1 goes through them.

          {{ find.report }}
```

In `breakdown`, also delete two things from that prompt: its section `## Another review`, up to and with
the line `{{ plain.report }}`, and in its first paragraph the sentence that begins "The skill code-review
is for Pass 1 only".
