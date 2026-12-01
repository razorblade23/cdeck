# PROTOTYPE, throwaway: what does a Workflow file look like? (cdeck #208)

Never merge. Nothing reads these files; only that the YAML ones parse was checked.
Field names are those of the prototype, not yet an implementation.

- `A-flat.yaml`: a list of Steps, branches jump to ids. Rejected.
- `B-nested.yaml`: a tree. Chosen as the shape.
- `C-markdown.md`: a Markdown document, one heading per Step. Rejected.
- `B2-nested.yaml`: **the result**, B revised for the decisions and for a later builder UI.

## Verdict

- YAML, a tree of Steps, in `~/.config/cdeck/workflows/*.yaml`, never loaded from a repository.
- The file name identifies the Workflow; `name` is shown; `version: 1` is required.
- `projects:` lists Projects by name; required, no "all" default, an unknown name is an error.
- Every Step has a unique `id` and a `type`: `agent`, `condition`, `issue`, `notify`, `gate`.
- A Condition step matches one earlier value exactly against `cases:`; `otherwise` is required
  (may be `[]`). No expressions. After a branch the Run continues with what follows the Condition.
- No jumps, no `end` Step.
- An Agent step is an optional `skill:` plus an inline `prompt:`. `changes_files` defaults to true.
- `output:` is JSON Schema in YAML with a top-level object. A field a Condition reads is a required `enum`.
- Everything that widens a Step (domains, read paths, web tools, Unix sockets, command timeout)
  is in a named `grants:` block in the same file; a Step's grants add up. `limits` and `model`
  are per Step. Package caches start empty each Step.
- `{{ ... }}` is a plain reference: `issue`, `task.title`, `<step>.<field>`, only to a Step certain
  to have run (never into a branch from outside it). Lists render one item per line. The Issue text
  appears only where `{{ issue }}` is written. A Condition's `value:` names a reference without braces.
- Issue steps take literal labels only.
- A file with an Issue step or `{{ issue }}` is refused at Dispatch on a Local Task.
- Files are plain data (nothing meaningful in comments or anchors), described by one JSON Schema
  cdeck publishes. Unknown keys are errors. Optional `description:` for anything worth keeping.
- An invalid file is listed with its error and can't be Dispatched; no fallback to the last good
  version. Files are re-read when listed and at Dispatch. A Run keeps the copy it began with.
- Reference pipeline: `ready_for_human`, `wontfix` and `blocked` only notify.

## Left to other tickets

`gate` syntax (#210), trigger syntax (#211), what a Notification may say (map), retries and the
file copy (#209), how grants become Claude Code settings, plugins included (#214).
