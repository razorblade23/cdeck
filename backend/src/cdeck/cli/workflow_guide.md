# Update your Workflow copies

You are an Agent in a Session of a Project that uses cdeck. The user wants their Workflow files to get what newer versions of cdeck's shipped Workflows do. cdeck never rewrites a Workflow file, so a copy keeps the review it was copied with. This document says how to update one without losing anything of the user's. All you need is here and in the `cdeck` command.

A file nobody touches keeps its steps, prompts and review. One thing reaches every file with a Merge step: cdeck now says whether a Run is ready to merge. So "this file needs no change" can be the right answer.

## Rules

- **Update cdeck first, then the files.** An older cdeck refuses a file with keys it doesn't know. Run `cdeck workflow kind agent`: its fields must include `thinking`, `keep_model` and `fallback`. Run `cdeck workflow kind merge`: it must include `reviewed` and `tested`. For the Note settings of group 1, `cdeck workflow kind agent` must include `notes`, and `cdeck workflow kind task` must include `category` and `supersedes`. If one is missing, stop and ask the user to update cdeck.
- **Work in a Session of the Project the file names** in `projects:`. A file that names several Projects is updated once, for all of them. What you put back must suit each: ask the user where it may not.
- **Work on a Task.** The Note below goes on it. Without one, make one with `cdeck task create "Update the Workflow copies"`.
- **Submit one Draft per file** (below). Only the user saves it, and nothing runs until they do. Never write to a Workflow file yourself.
- **Ask which groups the user wants**, unless they said. The three groups below build on each other, and each is usable without the next.

## 1. Read what is there

```sh
cdeck workflow list
cdeck workflow show ID
cdeck workflow templates
cdeck workflow templates small
```

`list` and `show` give the user's files that name this Project. `templates` gives the files cdeck ships: `triage`, `triage-local`, `trivial`, `small`, `implement` and `breakdown`. `implement` is what each Child Run of `breakdown` carries out.

Match each file of the user's to a shipped one by what its steps do, not by its name. Some files were never a copy of one. A file with no Merge step and no review has nothing to get from this document. Comments in a shipped file may name files of cdeck's own repository: you don't have it and don't need it.

## 2. Save the old files

The Workflows directory is `$XDG_CONFIG_HOME/cdeck/workflows/`, by default `~/.config/cdeck/workflows/`. cdeck keeps no history of a file. Before you draft anything, copy each file you will change into `workflows-before-<date>/` beside that directory, such as `~/.config/cdeck/workflows-before-2027-03-01/`. Never put the copy inside the Workflows directory, where cdeck would list it as a Workflow.

Write your new version in a temporary directory, outside the repository.

## 3. Change the file

### What the shipped files hold

| File | `thinking: high` | `thinking: medium` | `keep_model: true` | `reviewed` | `tested` |
| --- | --- | --- | --- | --- | --- |
| `small` | `implement`, `review`, `page-check` | none | `review`, `page-check`, `suite`, `describe` | `review.verdict`, `page-check.verdict` | `suite.outcome` |
| `trivial` | `implement`, `review`, `page-check` | none | `review`, `page-check`, `suite`, `describe` | `review.verdict`, `page-check.verdict` | `suite.outcome` |
| `breakdown` | `plain`, `page-check` | `review` | `plain`, `review`, `page-check`, `suite`, `describe` | `review.verdict`, `page-check.verdict` | `suite.outcome` |
| `implement` | `build` | none | none | none | none |

### Group 1: small keys, with nothing else changed

**`reviewed` and `tested`**, on the Merge step, name the steps whose word says that the work is good:

```yaml
- id: merge
  type: merge
  reviewed: [review.verdict, page-check.verdict]
  tested: suite.outcome
```

Write the user's own step ids and fields. Each is an `enum` field of a step's `output`, before the Merge step: an Agent or Model step for `reviewed`, an Agent step for `tested`. A bare name stands for the word `clean` in `reviewed` and `passed` in `tested`. Other words are written out: `{ value: audit.result, in: [ok] }`.

A Run is ready to merge when it gets to the Merge step and these hold, so that a step that would merge fails where they don't. That is new behaviour: say it in the Note.

- Name the step whose latest word is final. Where the file has one review, then a fix, then a second review as separate steps, neither is: the first stays `fix` after a good fix. Leave `reviewed` out, and tell the user that group 2 brings it.
- `tested` holds only if the step began on the very commit that would be merged and left the branch there. So the test step must not commit, and no step that commits may come after it.
- A Project without tests leaves `tested` out.
- Without a key, the Run page says that the Workflow doesn't name that step.

**`thinking`**, the Thinking level, goes on Agent steps only: `low`, `medium`, `high`, `xhigh` or `max`. The shipped files set it on the step that writes the code and on the steps that review it.

**`keep_model: true`** keeps an Agent or Model step on its own `model:` whatever model is chosen at Dispatch. The shipped files put it on every step that checks the work. It needs a `model:`. Where a step has none, ask the user before you add one, since that changes what runs it. It doesn't go in a `resolve`, `fix_checks` or `verify` block.

**`notes`, `category` and `supersedes`** go by the Category of a Note, which says what the Note is for: `spec`, `brief`, `decision`, `research`, `report`, `continuation` or `carry-over`. One without is a plain Note, called `plain`.

`notes`, on an Agent or Model step, names the Categories whose Notes `{{ task }}` shows in that step. Without it the step gets every current Note. The user's own Notes and Carry-over Notes are always shown, Superseded Notes never, and the text ends with how many were left out. The shipped files set it on the steps that implement, review and fix, on the Page check and on the step that describes the Pull request:

```yaml
- id: implement
  type: agent
  notes: [spec, brief, decision, research, plain]
```

| File | Steps with that `notes` |
| --- | --- |
| `small` | `implement`, `review`, `page-check`, `fix`, `tidy`, `describe` |
| `trivial` | `implement`, `review`, `page-check`, `fix`, `tidy`, `describe` |
| `breakdown` | `plain`, `review`, `page-check`, `fix`, `tidy`, `describe` |
| `implement` | `build` |

Keep `plain` in the list: an older skill or Session gives its Notes no Category. Leave `notes` off a step that writes a brief or a spec, and off Triage, which need everything.

`category` and `supersedes`, on a Task step with a `note`, say what its Note is. `category` takes any Category but `continuation` and `carry-over`, which only cdeck gives. `supersedes: true` marks the Task's earlier current Notes of that Category by Agents or cdeck as Superseded by the new one, never the user's, and needs a `category`. The shipped files set:

- `category: spec` and `supersedes: true` on the step that notes the spec (`post-spec` in `breakdown`).
- `category: brief` and `supersedes: true` on the step that notes the brief (`post-brief` in `small`).
- `category: report` on the Note of what still blocks after the last review Pass (`stuck-note`).
- No Category on the questions Triage asks.

### Group 2: the review loop, as a whole

One review lists findings, only blocking findings send the work back, at most twice, and what still blocks waits at a Gate. The author checks its own work first. These parts depend on each other: an old prompt under the new `findings` key would fail its Attempts. So don't add keys to old prompts. Start from the shipped loop and put the Project's own things back in.

| File | The loop and what follows it | What changes before it |
| --- | --- | --- |
| `small` | `polish`, `review`, `page-check`, `fix`, `stuck-note`, `overrule`, `look`, `tidy`, `suite`, `describe`, `merge`, `report-merged` | `brief`, `implement` |
| `trivial` | `polish`, `review`, `page-check`, `fix`, `stuck-note`, `overrule`, `look`, `tidy`, `suite`, `describe`, `merge`, `report-merged` | `implement` |
| `breakdown` | `polish`, `plain`, `review`, `page-check`, `fix`, `stuck-note`, `overrule`, `look`, `tidy`, `suite`, `describe`, `merge`, `tell-merged` | `spec`, `decompose` |

- **The Goal.** The work is judged against its text, so that text has a `Goal` and an `Out of scope`: `brief` writes them in `small`. In `breakdown` the skills of the `spec` and `decompose` steps do, at the end of this document.
- **The author's self-check.** The prompt of `implement` (and of `build` in `implement`) has it read its own diff before it returns, and its `output` has `checked` and `pages`. Take that prompt's text.
- **What the user said** reaches a prompt through `{{ your_words }}`, and the reviews read `{{ open_tasks }}`.
- **A list of findings** is named by `findings:`; cdeck fills in its shape. `tidy` answers it with `settles:`, and the Gate `overrule` rejects or defers findings with `findings:` on an answer.
- **The loop** is a `repeat` step with `max`, `until` and `last_pass: check_only`, and steps that run only `when` they are needed. It needs `version: 2`.
- A `breakdown` of the user's needs its `implement` file updated too.

Without group 3, take the Page check out as the comment at the head of the shipped file says.

Then carry over from the user's file: `projects`, names and descriptions, Grants (the shipped `python` and `node` are examples), the Project's Verify commands (below), the command the test step runs, the Project's own Gates and steps, Triggers, MCP servers, the models and limits the user chose, and what they added to a prompt that the shipped text doesn't say. Where one of theirs and the new loop can't both stand, ask.

- **A model or a limit** is carried over only where the user chose it. One that was only the default of the file they copied gives way to the new one, such as Opus on an old `review`. Where you can't tell, ask.
- **Verify commands** go in the `verify` block of every step that changes files: `implement`, `fix` and `tidy` in `small` and `trivial`; `fix` and `tidy` in `breakdown`; `build` in `implement`. `tidy` is new, so the user's file has none for it.

**Rules of the Project that sit in a review prompt** move into that repository's own documents: `CLAUDE.md` or `AGENTS.md`, at the root or in the directory the rule is about, or a document they point to. Every code review and the author read those. A rule blocks a merge only where its document says that breaking it does, in the rule itself or for its section, so ask the user which of them do. This changes the repository: show them the change and commit it the way the Project does.

### Group 3: extras

- **The Page check.** A second Agent uses the changed pages in the running app. It is the `page-check` step and the `look` Gate of the shipped loop, with `page-check.verdict` in `until` and `reviewed`. It needs a browser: fill in the `browser` Grant that the shipped file holds as a comment. The Grant also needs what the repository's own way of showing its pages reads or reaches, such as the program its preview script takes pictures with: read that script or document first. A Project with no interface leaves it out.
- **Codex as the main reviewer**, for a user with a Codex plan: paste the block under "Codex as the main reviewer" below. It needs group 2.

## 4. Check, note and draft

Check each new file until it is valid:

```sh
cdeck workflow validate small.yaml
```

Then add a Note to the Task that lists, for each file, everything of the user's that you **kept**, **moved** and **dropped**, each with the reason. Name where you saved the old file. A change in behaviour, such as a Merge step that can now fail, goes there too.

```sh
cdeck task note T-42 --category report - <<'NOTE'
## small.yaml

Old file: ~/.config/cdeck/workflows-before-2027-03-01/small.yaml

Kept: ...
Moved: ...
Dropped: ...
NOTE
```

Then submit the Draft, with the Note named in its reason. The file name of your new version doesn't matter, as `--workflow` names the file it changes.

```sh
cdeck workflow draft small.yaml --workflow small --reason "The review loop. What was kept, moved and dropped is in the Note on T-42."
```

Tell the user that the Draft is in the Workflows tab.

## 5. Copies of skills

The shipped `breakdown` names three skills of cdeck's own, which the user copied into `~/.claude/skills/` or a repository's `.claude/skills/`. Their shipped text ends this document. A copy of a skill has no Draft. Show the user the difference between their copy and the shipped text in the Session, save the old copy beside the saved Workflow files, and write only after their yes.
