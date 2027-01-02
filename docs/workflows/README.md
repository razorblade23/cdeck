# Example Workflows

Workflow files are YAML (`.yaml` or `.yml`) in `~/.config/cdeck/workflows/` (ADR-0014); cdeck never reads them from a
repository. Copy one there, set `projects:` to the name of your Project, and it appears under
**Run another Workflow** in the **⋯** menu on the Card of a Task of that Project. The format is in [`spec.md`](spec.md). In the browser,
**New Workflow** can [start from](using.md#creating-renaming-duplicating-and-deleting) any of the reference files, `triage.yaml` among them.

The reference files have no active [Verify commands](spec.md#verify-commands): where an Agent changes files they hold
a commented `verify:` example to fill in with your Project's own checks, and until you do, cdeck itself runs no check
after the Agent. Where a Workflow uses Verify commands, keep one file per Project: each command names
directories and tools of one repository, so a file that names several Projects fails in those that lack them. Press
[**Copy to Project…**](using.md#creating-renaming-duplicating-and-deleting) on the open file, change the commands and
directories in the copy to that Project's, and pick the copy in its Tracks. A file that depends on no repository, such
as `triage.yaml`, can name several Projects.

All of them work on Local and Linked Tasks alike, and write nothing to GitHub: what they have to
say is added to the Task as a Note. To answer a reporter on a Linked Task's Issue, add an
[Issue step](spec.md#steps) to your copy, which then can't be used on Local Tasks.

There is one reference Workflow for each way of working a Task, and a local variant of Triage. Copy the ones you want, then pick
them in the Project's settings: `triage.yaml` for Triage, and `trivial.yaml`, `small.yaml` and
`breakdown.yaml` for the [Tracks](tracks.md) you write, such as one for Effort `trivial`, one for
`small` and one for `large`. `implement.yaml` is the Workflow of the Child Runs of
`breakdown.yaml` and is not picked. cdeck ships no Workflow for a Kind you add to a Project, such as
`design`: write or copy one and pick it for the Track you write for it. `triage.yaml` offers the
Kinds and Areas with `{{ kinds }}` and `{{ areas }}` and leaves the `kind` field and the `items` of
the `areas` field without an `enum`, so it is offered every Kind and every Area of the
Project.
Copies you made before keep their long Notify messages, which Notifications cut to one line, until you copy the files again or edit them. A copy you made before declares `track:`, which is invalid now: [move it to `assess:`](tracks.md#setting-and-changing-an-assessment) by hand, as there is no automatic rewrite. The `trivial`, `small` and `breakdown` files need Parallel
Sessions on for the Project, because `/implement` changes files in the Task's Worktree. Where
they are off the file is listed as unusable and can't be Dispatched. `triage.yaml` and
`triage-local.yaml` change no files and have no such need. Pick `triage-local.yaml` instead of
`triage.yaml` only where a [Backend](../setup.md#backends) is set.

## Version 2 files

A file that says `version: 2` may use a [Guard](spec.md#guards-adr-0063), [`when`](spec.md#steps-that-run-only-when-needed-adr-0080) and a [Repeat step](spec.md#repeat-steps-and-passes-adr-0063), and every reference file here is version 2, as are the Starting points. Version 1 copies you made earlier keep running as they are: cdeck moves nothing.
On the Run page a Repeat is one Step with its Passes under it, each a fold headed "Pass 1 of 2" with its own Steps, Attempts and costs; see [The Run page](using.md#the-run-page).

### Moving a version 1 file to version 2

Cdeck never rewrites your files, and there is no converter: a version 1 copy under `~/.config/cdeck/workflows/` runs as it always did, and you move it when you want its flat shape. The reference files are the worked examples. Version 1 nested every fork as a Condition, so the path for each outcome was a branch, and the review, the fix and the recheck were written out again for each Pass:

```yaml
version: 1
steps:
  - id: implement          # ... ask, assess
  - id: implemented
    type: condition
    value: implement.outcome
    cases:
      done:
        - id: review       # ... a Notify for needs_info is in `reviewed`'s `otherwise`
        - id: reviewed
          type: condition
          value: review.verdict
          cases:
            clean: [suite, tested (Condition: merge, report-merged | report-tested)]
            fix:   [fix, recheck, suite-fixed, rechecked (Condition), fixed-tested (Condition),
                    merge-fixed, report-fixed-merged, report-fixed-tested, report-fixed-left]
          otherwise: [report-unreviewed]
    otherwise: [report]
```

Version 2 says such a review and fix as a flat list, with a Guard where a branch only said "tell you and stop", and a Repeat where a step was copied for a second Pass:

```yaml
version: 2
steps:
  - id: implement          # ... ask, assess, and
    guard: { when: { outcome: [done] }, otherwise: "Implement {{ implement.outcome }}. Check the result on the Run page." }
  - id: polish
    type: repeat
    max: 2
    until: { value: review.verdict, in: [clean] }
    steps:
      - id: review         # Pass 2 confirms the brief; guard: { when: { verdict: [clean, fix] }, ... }
      - id: fix
    guard: { when: { met: [true] }, otherwise: "... Nothing was merged: finish it in a Session on this Task." }
  - id: suite
    guard: { when: { outcome: [passed] }, otherwise: "... Nothing was merged: ..." }
  - id: merge
  - id: report-merged
```

To move a copy of your own:

1. Change `version: 1` to `version: 2`. Nothing else is needed for a file with no fork to flatten: it is the same file.
2. Where a Condition's `otherwise` or one case only sent a Notify step and ended, put a [Guard](spec.md#guards-adr-0063) on the step the Condition reads, with `when` the values that let the Run carry on and `otherwise` the message. Its Notification is the Run's, the Steps not reached are Skipped, and a Run it stops ends Completed. A Step's `assess:` is applied before its Guard, so an Escalate still moves the Task.
3. Where a review and its fix were written out for each Pass, put them in a [Repeat step](spec.md#repeat-steps-and-passes-adr-0063) with `max` and an `until` on the review's `verdict`. The second Pass's review reads `{{ <repeat>.pass }}`, `{{ review.brief }}` and `{{ fix.summary }}` of the Pass before, where its own prompt used to be a copy of the first with a few lines more. Keep the Merge step and what follows it outside the Repeat, and put a Guard on the Repeat's `met` for the case that it ended unclean.
4. Remove the steps that only existed on the branches you flattened, and any Step id your Notify messages or prompts read from them (`recheck`, `suite-fixed`, `merge-fixed`). A message that read `{{ recheck.verdict }}` reads `{{ review.verdict }}`, the review's last Pass.
5. Check it on the Workflows page: a file that is not valid version 2 says where and why, and a version 1 file that uses a Guard or a Repeat says to use version 2.

`trivial.yaml`, `small.yaml` and `breakdown.yaml` have since got a [review Repeat](#the-review-repeat) that their
version 1 files had nothing like.

## Updating a copy of yours

cdeck never rewrites a Workflow file, so a copy keeps the Steps and the review it was copied with ([ADR-0079](../adr/0079-an-agent-updates-your-workflow-copies-by-a-guide-and-old-files-keep-working.md)).
The one thing that reaches every file with a Merge step is [whether a Run is ready to merge](spec.md#ready-to-merge-adr-0073).
To bring a copy up to date, have an Agent in a Session of the Project follow `cdeck workflow guide`.
It saves the old file, notes on its Task what it kept, moved and dropped, and submits a Draft that only you save.
The guide is `backend/src/cdeck/cli/workflow_guide.md`: change it with the files it describes.
The skills in [`skills/`](skills/) are also in the package, at `backend/src/cdeck/workflows/skills/`, from where the guide prints them: change both.

## Before you start

The examples are not self-contained. Before a first Run:

1. **Install the skills they call.** The steps that implement run `mattpocock-skills:implement`, and
   the brief of `small.yaml` runs `mattpocock-skills:triage`, from the `mattpocock-skills` Claude Code
   plugin in the official marketplace. Install it in Claude Code with
   `/plugin install mattpocock-skills@claude-plugins-official`. Without it, those steps fail.
   `triage.yaml` and `triage-local.yaml` need no skill.
   For `breakdown.yaml`, also copy the three skills in [`skills/`](skills/) (`breakdown-grill`,
   `breakdown-spec` and `breakdown-tickets`) to `~/.claude/skills/`, each as its own folder, and install
   `mattpocock-skills:code-review`, which its review uses, and `mattpocock-skills:pr`, which other steps use. The reviews of
   `trivial.yaml` and `small.yaml` use no skill.
2. **Set the skills up for your repository.** `/triage`, which the brief of `small.yaml` runs, reads
   how your repository's issue tracker and labels are set up. Run `/setup-matt-pocock-skills` once in a Claude Code session in the
   Project's checkout.
3. **Labels need no setup.** `bug`, `enhancement`, `needs-triage`, `needs-info` and
   `ready-for-agent` are cdeck's own Labels on the Task: Task steps add and remove them in cdeck,
   so nothing is created in the repository and nothing is written to the Issue's labels.
   `triage.yaml` sets only `needs-info` of these; `bug` and `enhancement` are set by `small.yaml`.
4. **Fill in your checks and toolchain.** In `trivial.yaml`, `small.yaml`, `breakdown.yaml` and `implement.yaml`,
   replace the placeholders of each commented `verify:` block with your Project's lint and format checks and the folders
   they run in, and uncomment it. Without it cdeck itself runs no check after the Agent. Their `python` and `node`
   Grants are examples for those toolchains: replace them with what your Project needs, in the steps' `grants:` too.
   For the Page check of `trivial.yaml`, `small.yaml` and `breakdown.yaml`, fill in the commented `browser` Grant, or leave
   the step out ([how](#the-review-repeat)).
5. **Check the machine-specific paths.** The `node` grant's read path in `trivial.yaml`, `small.yaml`,
   `breakdown.yaml` and `implement.yaml` is an example of a Node from nvm, as the
   [setup wizard](../../scripts/setup-wizard.sh) installs it. Put in the folder of your version, which
   `dirname $(dirname $(which node))` prints, and change it when you change versions. The folder above it,
   with every version, is not enough: a step's programs would not find `node` or `npm`
   ([why](spec.md#grants-and-values)). A Node from your distribution, under `/usr`, needs no path.
6. **Do not grant a cache folder.** Each step gets a [private, writable cache](spec.md#grants-and-values),
   so tools that follow XDG, such as `uv`, and npm work without help. A `read` path such as
   `~/.cache/uv` mounts your real folder read-only, which makes the tool fail with "Read-only file
   system". Point any other tool into the step's cache with a Grant's `caches`, such as
   `caches: { CARGO_HOME: cargo }`. `CARGO_HOME` also moves cargo's configuration and installed
   programs, so the toolchain's `bin` still needs a `read` path.
7. **Turn on Parallel Sessions** for the Project under **Edit project** if you copy a Workflow that
   changes files, then pick the Workflow for Triage and for each Track in the same form.

The prompts of every Agent step that may ask ask for a recommended answer with every question,
which is what **Go with recommended** relies on. Keep that if you change them.

The planning prompts (the brief in `small.yaml`, the spec and the Child Tasks in `breakdown.yaml`) name
[`{{ parallel_work }}`](spec.md#parallel-work) and ask for an overlap with another unfinished Task to be named in what you approve.
The prompts of the steps that change files name it too, and ask for small edits to files another Task has changed.
A copy you made before is left as it is.

The `node` and
`tests` grants and the `usd` and `minutes` limits are the ones the prototype used. Some read paths are
[refused](spec.md#grants-and-values), such as those exposing credentials. Review what `/implement`
changed like a stranger's pull request.

Each Track Workflow's `implement` and (in breakdown) `grill` and `review` step has an `escalate` outcome, wired to
[`assess:`](spec.md#assessments-adr-0061). Its output names the Effort or Kind it needs and a reason.
It gives only the parts it revises, and cdeck works out the Track again ([Tracks](tracks.md#setting-and-changing-an-assessment)).
The `reason` field is required by the declaration, so the prompts say that and the parts it revises
only matter when escalating.

## Models

A step with no `model:` takes the Default model, which may be the most expensive one, so the
examples choose where it matters:

- The steps that implement (`implement` in `trivial.yaml` and `small.yaml`, `build` in
  `implement.yaml`) run on Sonnet at [Thinking level](spec.md#steps) `high`, which writes code from a settled Task or brief well enough. See [The author's own check](#the-authors-own-check).
- The `review` step of `trivial.yaml` and `small.yaml`, the `plain` step of `breakdown.yaml` and the `page-check`
  step of all three run on Sonnet at `high`, and so does the implementer: the models were chosen by experiment.
- `triage.yaml` runs on Sonnet at `medium`. In a replay Haiku judged the Track as well, but it missed
  half the duplicates ([ADR-0089](../adr/0089-triage-reads-the-code-and-may-suggest-closing-a-task.md)).
- `tidy` runs on Sonnet: it fixes what a review listed as small.
- The `suite` steps run on Haiku: they only run the tests and report.
- The `describe` steps run on Haiku too: they only write a text from the diff and the history.
- The `review` step of `breakdown.yaml` runs on Opus at `medium`, and so does the Spec reviewer it starts, as the
  Spec review finds the wrong behaviour. The Standards reviewer runs on Sonnet: in the
  retrospective of T-670 a Standards review on Opus cost an estimated $1.44, against $0.24 on Sonnet.
- The `fix` steps keep the Default model.

With a Codex plan, [Codex can be the main reviewer](codex-review.md).

A model chosen at Dispatch overrides all of these, except on a step with
[`keep_model: true`](spec.md#keeping-a-steps-model-adr-0078). The `review`, `page-check`, `suite` and
`describe` steps of `trivial.yaml`, `small.yaml` and `breakdown.yaml` have it, and so has `breakdown`'s
`plain`, as they check or only report.
The steps that implement commit as soon as the tests their change affects pass, before any review,
and again after each round of fixes, so that a step stopped at its time limit leaves its work on the
branch. Each of them that changes files (`implement`, `fix` and `tidy` in `trivial.yaml` and `small.yaml`, `fix` and `tidy` in
`breakdown.yaml`, `build` in `implement.yaml`) also runs, before it returns, the lint and format checks that
the repository itself defines (in its CI or its documentation), fixes what they find and commits, so that CI
does not refuse the Merge for them. The prompts name no tool, so the Workflows suit any Project. The report-only
`suite` steps do not.

## The author's own check

The Agent that writes the code in `trivial.yaml`, `small.yaml` and `implement.yaml` checks its work before it returns. It reads its own diff against the merge-base: every point of the Task and its brief with the test that would fail if the code were wrong, what each changed function can get wrong, text the change made false, the repository's written standards (`CLAUDE.md` and `AGENTS.md` and what they point to), and anything nobody asked for, which it removes. It fixes what is really wrong, commits, and lists it in the output `checked`. Its prompt also names [`{{ your_words }}`](spec.md#your-words).

Where it changed a page, it then looks at it at phone and desktop size, the way the repository documents, leaves the app built and puts the commands that show each page and state in the output `pages`, which is empty otherwise. An `implement` Child Run puts those commands in `summary` too, as only that reaches the Parent Run. The check is no review: `trivial`, `small` and `breakdown` have a [review Repeat](#the-review-repeat) with fresh Agents, and `implement` still has none.

## What a step reads of the Task's Notes

The steps of `small`, `trivial`, `breakdown` and `implement` that implement, review or fix, the Page check and `describe` have [`notes: [spec, brief, decision, research, triage, plain]`](spec.md#the-notes-a-step-is-given-adr-0084), so a report of finished work doesn't reach them. Your own Notes and Carry-over Notes always do. Triage and the steps that write a brief or a spec get every current Note.

## triage.yaml

The Workflow for Triage ([ADR-0089](../adr/0089-triage-reads-the-code-and-may-suggest-closing-a-task.md)):
one read-only Agent step on Sonnet at [Thinking level](spec.md#steps) `medium` (10 minutes, 2 USD),
with no skill and no Grants. It reads the code the Task is about, searches the Project's other Tasks
([`{{ tasks_folder }}`](spec.md#the-other-tasks-adr-0089)) and is told what already blocks the Task
(`{{ blocked_by }}`). It describes the Task and changes nothing: it neither looks for the cause of a
bug nor designs the change, and runs no tests. It needs no code and no Kind for bugs, so it suits any
Project.

It returns `kind`, `effort`, `areas`, `claim` (whether the code bears out what the Task says),
`likelihood`, `harm` and `risk_reason` (for a bug), `suggestion`, `suggestion_reason`, `related`,
`overlaps`, `note` and `reason`. Its `assess:` fires on every `suggestion` but `needs_info`:

- The Assessment is saved, and `note` is written on the Task as a
  [Note of the Category `triage`](spec.md#the-note-of-an-assessment-adr-0089), which the next Workflow
  gets as a first look to check. The Run ends as Completed, and the Workflow of the Track the
  Project's rules give the Assessment begins as a new Run, approved by your original Dispatch or label
  (see [Tracks](tracks.md#what-approves-the-next-run)). A Track whose Workflow is `human` begins no
  Run, sets `ready-for-human` and notifies you.
- `duplicate`, `already_done` or `not_worth_doing` may make a
  [Close suggestion](tracks.md#a-close-suggestion-adr-0089), and `blocked` a
  [blocker suggestion](tracks.md#a-blocker-suggestion-adr-0089): the Run waits at a Gate that cdeck
  adds, before the Assessment is saved.
- `needs_info`: the Run is [Asking](using.md#asking): you are asked the questions in
  `suggestion_reason` in cdeck, each with a recommended answer. Your Answer runs the step again, and
  the rest of the Workflow acts on what it returns then. Carry on without answering and the Task is
  not assessed: a Task step removes `needs-triage` and adds `needs-info`, another adds the questions
  to the Task as a Note, a Notify step tells you, and the Run is Completed.

To answer the questions later, add a Note to the Task (or edit its text) and Dispatch the Workflow
again: the new Run holds the questions and your answer. A Run that has Completed leaves the Task
free for it.

A Project's own rules, such as what makes an Effort `large` there, go into your copy's prompt in
place of the line "(Your Project's own rules go here.)".

## triage-local.yaml

[`triage-local.yaml`](triage-local.yaml) is a Triage as one [Model step](spec.md) on `backend: local`: one call to a small local model, with no tools and no skill, so it reads the Task's text, plus a little local context: the Project's other open Issues (those of Linked Tasks only: Local Tasks are not listed) and its latest commits (`{{ open_issues }}` and `{{ commits }}`, see [Context for Model steps](spec.md#context-for-model-steps)). The model may list the numbers of open Issues that look like duplicates in an `overlaps` field, which the Notify messages of wontfix, blocked and other outcomes show, and which a routed Task adds to the reason as `Overlaps open #12, #34.` (the `overlaps` key of `assess:`); it is advisory and never picks a Kind, an Effort or an outcome. Its prompt comes from
[Local models for triage](../research/local-triage.md), reworded to fit any Project, and its `kind` field has no `enum`, so it is offered every Kind of the Project. Set up a Backend named `local` first
([Backends](../setup.md#backends), and Ollama at `Nice=10`); until then the file is invalid and
the Workflows page says so.

It returns `outcome` (`routed`, `needs_info`, `wontfix` or `blocked`), `category`, `comment`, `kind`,
`effort`, `areas`, `reason` and `overlaps`. It assesses a `routed` Task. `needs_info` is asked of you
as in `triage.yaml`; carry on without answering and a Condition on `category` also adds the Label
`bug` or `enhancement`. `wontfix` and `blocked` only send a Notification. It writes no `triage` Note
and makes no suggestion, as a Model step on a local Backend may not
([ADR-0032](../adr/0032-model-steps-get-context-not-tools.md)).

What differs from `triage.yaml` in use, besides that:

- A failed local call (Backend not answering, the time limit, an answer that doesn't fit the
  schema, a prompt too long) is [followed once by a call on Claude](spec.md#fall-back-to-claude),
  with Haiku unless you chose a Claude Code model at Dispatch.
- Local calls are counted by their own cap, one at a time by default, and wait for no Claude step.
- **An Assessment it gives waits for you.** The Task gets the Assessment and the reason, the Run
  is Completed, and no follow-on Run begins, even when your Dispatch of Triage was the Approval. That
  holds for an Assessment given by the Claude fallback as well. `▷ Run` on the Card then begins the
  Workflow of the Task's Track ([Tracks](tracks.md#what-approves-the-next-run)).
- It cannot read the code or the other Tasks, so it cannot tell that a Task is already built, and how
  often it is right depends on the model you run. The research found `gemma4:e4b` right on 80% of 15
  of cdeck's own Issues, with an earlier wording of the prompt, so read its Assessment before you
  Dispatch it.

## trivial.yaml

[`trivial.yaml`](trivial.yaml): the `/implement` Agent step runs at once in the Task's Worktree, with
no Gate before the work. The Agent commits what it changed to the Task's branch whatever the outcome, and never
pushes, so you can open a Pull request. It may return `needs_info`, and the Run is then Asking, or
`escalate` with an `effort` (`small` or `large`) or the `human` `kind`, and a `reason`. When it is `done`, the
work goes into a review Repeat that ends. A Run that goes well asks you nothing.

### The review Repeat

`trivial.yaml` and `small.yaml` have the Repeat described here, and [`breakdown.yaml`](#breakdownyaml) has it
with a second reviewer in Pass 1.
These files run on Claude Code alone. With a Codex plan, paste [the Codex block](codex-review.md) into
your copy: Codex reviews in Pass 1, and `review` marks what it found. The package holds the same text
(`backend/src/cdeck/workflows/codex-review.md`), and a test keeps the two identical.

`polish` is a Repeat of at most three Passes. It holds `review`, `page-check` and `fix`, ends as soon as
both checks are `clean` (`until` is a list), and with `last_pass: check_only` the third Pass only checks,
so no fix goes unreviewed. So the work is sent back at most twice.

1. **`review`** is one plain pass by a read-only Agent (Sonnet at Thinking level `high`, `keep_model`,
   the `python` Grant, 30 minutes and 5 USD), with no skill. It judges the diff against the Task's text,
   and `small` also against the brief. Pass 1 reads the whole branch. From Pass 2 on it settles its own
   list and reads only what the fix changed (`git diff <head of the last Pass>..HEAD`). It reads
   `CLAUDE.md` and `AGENTS.md`, at the root and in each directory the change touches, and the documents
   they point to ([ADR-0077](../adr/0077-a-projects-review-rules-are-in-its-own-documents-and-a-rule-blocks-only-where-it-says-so.md)).
   It returns its [list of findings](spec.md), and `verdict` (`clean`, `fix` or `needs_info`),
   `tidy_ups` (`none`, `some`), `brief` for one fixer, `page_check` (`needed`, `not_needed`), `head`,
   `note` and `questions`. Each finding is blocking, a tidy-up or other, by one bar written out in the
   prompt ([ADR-0070](../adr/0070-a-finding-blocks-only-with-a-wrong-outcome-and-every-finding-ends-with-one-disposition.md)):
   only a wrong outcome, an unmet point of the spec, a missing test, unasked work, a broken rule that says
   it blocks, or a secret sends the work back. `needs_info` makes the Run Asking; carrying on without an
   answer ends the Run with nothing merged.
2. **`page-check`** runs only `when` the review says `page_check: needed`: a second Agent (Sonnet at
   `high`, `keep_model`, 60 minutes and 5 USD) uses the changed pages in the running app, at phone and
   desktop size, and keeps a list of findings of its own
   ([ADR-0074](../adr/0074-a-change-to-what-a-user-sees-gets-a-page-check-by-an-agent-that-uses-the-pages.md)).
   It changes no files and needs no design skill. It shows the pages the way the repository documents, or
   serves the app against the fakes of its tests, and reads the author's `pages`. A page it could not see
   is said apart from its verdict (`pages: unseen`), so it spends no fix.
3. **`fix`** (the Default model, 60 minutes and 10 USD) gets the Task, the brief, your words
   (`{{ your_words }}`) and both briefs. It fixes what they list in the smallest way, or disputes an item
   with evidence; the next review decides. It returns `fixed`, `partial` or `needs_info`, and the `pages`
   it changed.

After the Repeat:

- **What still blocks** after the third Pass (`polish.met` is false): `stuck-note` adds a Note of the Category `report` with the
  open findings, and the Gate **`overrule`** asks you. `wrong` rejects them, `defer` makes a Task of each,
  and both go on to the tests; `stop` ends the Run with nothing merged. You can mark single findings.
- **A page nobody could see** (`page-check.pages` is `unseen`): the Gate **`look`** says which. Look
  yourself and answer `looked`, or `stop`.
- **Tidy-ups**: where the review left some (`tidy_ups: some`), **`tidy`** (Sonnet, 30 minutes and
  5 USD) fixes them without another review, and `settles` the review's list. It changes only documents,
  comments, tests and names, never behaviour.
- **`suite`** (model Haiku) runs the repository's full test suite once, as the steps that implement and fix
  run only the tests their change affects. It repairs nothing. It returns `passed` only if everything the
  repository documents as its tests ran; if a part could not run it returns `not_run`, naming it, and
  its `fails_on` fails the step and the Run, so it shows under **Needs you** and you can **Retry from**
  `suite`. A test that skips itself with a reason is only named, unless every test of a part did. Where the step returns `failed`, a Guard
  ends the Run Completed, with nothing merged.
- **`describe`** (model Haiku, 10 minutes and 1 USD) writes the Pull request's description with the skill
  `mattpocock-skills:pr`, from the branch's diff, the Task and `{{ history }}`, with what blocked and was
  fixed, what was deferred and what you overruled. If it fails, the Run goes on, and the description has
  the summaries of the steps that changed files
  ([spec](spec.md#writing-the-pull-requests-description-adr-0067)).
- The [Merge step](spec.md#merging-adr-0042) has `reviewed: [review.verdict, page-check.verdict]` and
  `tested: suite.outcome`, so a Run that reaches it with them is
  [ready to merge](spec.md#ready-to-merge-adr-0073). It merges the Task's Pull request if the Project's
  **Let Runs merge without you** is on and the Task's Track **May merge without you**, and is Skipped otherwise, so a copy of the file merges nothing
  until you allow it. A Notify step follows. The step also turns on
  [fixing failed checks](spec.md#merging-adr-0042) (`fix_checks:`, ADR-0048; see
  [Fixing failed checks](#fixing-failed-checks)) and `resolve: {}`
  (see [Resolving Conflicts at the merge](#resolving-conflicts-at-the-merge)).

The file is `version: 2` ([ADR-0063](../adr/0063-workflow-version-2-adds-guards-and-a-bounded-repeat.md),
[ADR-0080](../adr/0080-a-step-can-say-when-it-runs-and-a-repeats-last-pass-can-end-at-its-check.md)).
A Guard on `implement`, on `review`, on each Gate and on `suite` ends the Run, Completed, with a
Notification that says how. A model chosen at Dispatch reaches `implement`, `fix` and `tidy`, not the
steps that keep their model (see [Models](#models)).

The **browser Grant** of the Page check is a commented example under `grants:`. Fill it in, also
with what your repository's own way of showing its pages reads or reaches, uncomment it and add `browser`
to `implement`, `page-check` and `fix`.

Where your Project has no use for a step, leave it out:

- **No interface:** take out `page-check` and the `look` Gate, `page-check.verdict` from the Repeat's
  `until` and the Merge step's `reviewed`, `{{ page-check.findings }}` from `stuck-note`, and the parts
  of the `review` and `fix` prompts that name `page-check`.
- **No tests:** take out `suite` and the Merge step's `tested`, and the words about the test suite in the
  last Notification.
- **No GitHub repository:** change nothing. The Merge step is Skipped and still says whether the Run is
  ready.

## small.yaml

[`small.yaml`](small.yaml): a read-only `brief` Agent step writes an agent brief, which may ask you
questions (`needs_info`). The brief starts with a `Goal`, one or two sentences on what is different for whom
afterwards, and ends with `Out of scope`; where the Agent can't tell what the Task is for, it asks. The Run then stops At a Gate and asks whether to note the brief and
implement it. Answer `no` and nothing is written: the Run is Completed. Answer `go` and a
Condition on `category` adds the Label `bug` or `enhancement`, a Task step removes
`needs-triage` and adds `ready-for-agent`, another adds the brief to the Task as a Note of the Category `brief`, which supersedes an earlier brief, and then the `/implement` Agent step runs with the brief
in its prompt through `{{ brief.brief }}`; it commits what it changed to the Task's branch whatever
the outcome, and never pushes. Its prompt says not to run `code-review`.
`/implement` may return
`needs_info`, so the Run is Asking (carry on without answering and the Notify step only reports
it), or `escalate` to `large` or `human`.

After `/implement`, the file is [`trivial.yaml`](#trivialyaml) from the [review Repeat](#the-review-repeat) on,
with the same steps, limits and Gates. The one difference is the spec: the review, the Page check and the
fix also get the agent brief you approved at the Gate (`{{ brief.brief }}`), so what you approved is
checked against what was built.

## breakdown.yaml

[`breakdown.yaml`](breakdown.yaml) is the [Breakdown](breakdown.md), for large work: a Task
too big for one `/implement` step. It has no triage part, as Triage has routed the Task to it. Copy it together with
[`implement.yaml`](implement.yaml), which each Child Run carries out. The Project must be a
repository; it need not be Linked to GitHub. It goes the long path:

1. A read-only `grill` Agent step grills the Task, a round of questions at a time. It declares
   `ask` for `needs_info`, so each round asks you questions, each with a recommended answer, and
   reruns with your answers until it returns `done` with the `decisions` it settled, including the
   glossary terms and ADRs to write. It declares `assess:` for `escalate`, to a smaller Effort or to
   the `human` Kind. In `breakdown.yaml` it is the `grill` step, not `spec`, that escalates. A read-only
   `spec` Agent step then writes the spec from the Task and those decisions. It may ask you if
   something can't be decided, and can't escalate.
2. The spec Gate asks whether to note the spec and plan the work. `no` writes nothing and the Run
   is Completed, with a Notification that says so (a Guard on the Gate's `answer`).
3. On `go`, a Task step adds the spec as a Note of the Category `spec` on the Task, which supersedes an earlier spec. The spec stays a Note: it lives only
   there, in cdeck, and in the Run's `spec` output.
4. A read-only `decompose` Agent step returns `subtasks`: a list of items, each with a `title`, a
   `body` and an optional `blocked_by`, the indexes of the earlier items. Its prompt requires each
   body to stand alone, with acceptance criteria and the context a Child Run needs, as that run
   sees only its own Task. It may ask you, too, if it can't choose the granularity or blockers. Read the list in the Run's page.
5. The plan Gate asks whether to approve the plan, and shows the Workflow and the Child Tasks as they
   will be written. `no` completes the Run, with a Notification that no Child Task was created. Your
   `go` is the Approval of every Child Run, and then:
   - A Task step creates the items as Child Tasks of the Task, labelled `ready-for-agent`, however
     many there are, each Blocked by every item its `blocked_by` names.
   - A Delegate step begins one Child Run of `implement` on each Child Task. They run one at a
     time, and one that builds on another starts from that one's branch, so they form a stack.
     The `implement` Agent step must commit, or its Child Run Fails.
   - A Join step holds the Run At a Join until every child is Completed or Cancelled.
   - A Combine step merges the Completed children's branches onto the Parent Task's branch, in its
     Worktree. A Cancelled child is left out. An Agent resolves any Conflicts (`resolve: {}`), and
     a Gate that cdeck adds then asks whether to keep what it made.
   - A Condition `told` reads the Join's `outcome`, with a Guard: where a Child Task was Cancelled
     (`some_cancelled`), the Run ends here, Completed, with a Notification that lists the Child Tasks
     left out (`combine.left_out`) and says nothing was reviewed or merged. Nothing is reviewed, fixed
     or tested then, so the Run never rebuilds a Cancelled child's work, and you finish in a Session
     on the Task.
   - The Repeat `polish` is the [review Repeat](#the-review-repeat) of `trivial.yaml` and `small.yaml`, on the
     combined branch (`max: 3`, `last_pass: check_only`, until `review` and `page-check` are `clean`).
     It differs in this:
     - **`plain`** (Sonnet at `high`, `keep_model`, 45 minutes, Pass 1 only) is a plain review of the whole
       branch against the spec, the Child Runs' summaries and your words. It returns one text, `report`,
       of numbered findings with proposed grades. It may not ask: what it would ask goes into the report.
     - **`review`** (Opus at `medium`, `keep_model`, 45 minutes) keeps the one list. It is the
       orchestrator of
       [ADR-0045](../adr/0045-workflow-reviews-are-an-orchestrator-that-runs-the-two-axis-review-and-briefs-one-fixer.md).
       In Pass 1 it runs the skill `code-review` (the Standards reviewer on Sonnet, the Spec reviewer on
       Opus), then judges the findings of all three reports by the bar, and makes one of two that name the
       same fault. From Pass 2 on it runs no skill, and settles its list and reads what the fix changed.
       It also reads the Conflicts an Agent resolved, and may `escalate` to `human`. The `spec` is what it
       judges against: a Child Task's "Out of scope" binds only its own Run. A review waiting on your
       decisions (`needs_info` carried on unanswered, or an `escalate` that leaves the Track as it was)
       ends the Run with its Guard.
     - **`page-check`** and **`fix`** get the spec in place of the Task and brief, and the Child Runs'
       summaries show how the authors showed their pages.
     - [`{{ your_words }}`](spec.md#your-words) holds what you said in each Child Run too, and there your
       later word wins over the spec.
   - Then `stuck-note`, the Gates `overrule` and `look`, `tidy`, `suite` and `describe` as
     [after the Repeat](#the-review-repeat) in `small`. `describe` gets the Child Tasks built, those left out and
     the Conflicts an Agent resolved from `{{ history }}`.
   - A Merge step with `reviewed: [review.verdict, page-check.verdict]` and `tested: suite.outcome` merges
     the Pull request of the combined branch only where the Project's **Let Runs merge without you** is on and the Tracks allow it:
     otherwise it is Skipped and you merge or open the Pull request yourself.
   - The `tell-merged` Notify step says the Pull request was merged if the Project and the Tracks let it merge, and
     otherwise that it waits for you. Each other ending is a Guard's Notification, which says nothing was
     merged.
   - The Merge step has `resolve: {}` and `fix_checks:` too, as in `small`.

The Gate messages use no template filters, so they can't count the list.

To leave out the page check or the tests, do as [the review Repeat](#the-review-repeat) says.

## implement.yaml

[`implement.yaml`](implement.yaml) is what each Child Run of `breakdown.yaml` carries out on its
Child Task. It declares no `assess:`, which is what lets it be a Delegate step's target: a Child Run
never changes its Task's Assessment. It has no Merge step: it runs no checks, so there is no place where its checks
passed, and as a Child Run's Workflow the step would always be Skipped, as a Child Run's work reaches
the default branch through its Parent Run (see [Merging](spec.md#merging-adr-0042)).

## Resolving Conflicts at the merge

The Merge step of `small`, `trivial` and `breakdown` has `resolve: {}` (ADR-0068): where the branch
conflicts with the default branch, an Agent [resolves it](spec.md#resolving-a-conflict-adr-0068).
What it resolved is merged without you only if it was tested. The files can't know a Project's test
commands, so they name none: a Project whose Pull requests get checks on GitHub needs nothing more,
and one without needs `verify` commands under `resolve:`, or the step is Skipped and the resolved
branch waits for your **Merge**. The Merge step that Run children adds has no `resolve:`. A copy of
your own is not changed: add the line to it, or turn it on in the web editor.

## Fixing failed checks

The Merge step of `small`, `trivial` and `breakdown` has `fix_checks:` (ADR-0048), with the default two
rounds and the grants of the Workflow's `fix` step. The Merge step that Run children adds has none. Without
the block, a failed check Fails the step with `merge_check_failed`. With it:

- The step waits until no check on the commit is running, so that every failure is known together. If
  checks are still running when the 60 minutes run out, it Fails with `merge_check_failed` and no
  round starts.
- It then runs an Agent Attempt on the Task's branch. Its prompt lists each failing check and an excerpt
  of its log. The Agent fixes and commits, or says it can't. It may not ask.
- The step pushes the new commit, waits for that commit's checks (a fresh 60 minutes) and merges only
  that commit.
- It Fails with `merge_check_failed` where the Agent leaves no commit, gives up or asks, or where checks
  still fail after the last round. No Gate follows: nothing waits for you.
- Its `fixes` output has an entry for each round with the `checks`, the `commit` and the Agent's
  `summary`, and is empty where no round ran. A Notify template can use `{{ merge.fixes }}`.
- A Retry starts the step afresh, with every round available again and `fixes` empty. A round that
  failed only on changed refs (`refs_changed`) with a new commit can be Accepted.

A copy in `~/.config/cdeck/workflows` or `.cdeck/workflows` is yours and is not changed: copy the
`fix_checks:` block into it, or add it in the web editor.
