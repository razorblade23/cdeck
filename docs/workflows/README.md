# Example Workflows

Workflow files are YAML (`.yaml` or `.yml`) in `~/.config/cdeck/workflows/` (ADR-0014); cdeck never reads them from a
repository. Copy one there, set `projects:` to the name of your Project, and it appears under
**Run another Workflow…** on a Task of that Project. The format is in [`spec.md`](spec.md). In the browser,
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

Cdeck never rewrites your files, and there is no converter: a version 1 copy under `~/.config/cdeck/workflows/` runs as it always did, and you move it when you want its flat shape. The reference files are the worked examples, and `trivial.yaml` is the one to read first. Version 1 nested every fork as a Condition, so the path for each outcome was a branch, and the review, the fix and the recheck were written out again for each Pass:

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

Version 2 says the same as a flat list, with a Guard where a branch only said "tell you and stop", and a Repeat where a step was copied for the second time round:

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
3. Where a review and its fix were written out for each round, put them in a [Repeat step](spec.md#repeat-steps-and-passes-adr-0063) with `max` and an `until` on the review's `verdict`. The second round's review reads `{{ <repeat>.pass }}`, `{{ review.brief }}` and `{{ fix.summary }}` of the Pass before, where its own prompt used to be a copy of the first with a few lines more. Keep the Merge step and what follows it outside the Repeat, and put a Guard on the Repeat's `met` for the case that it ended unclean.
4. Remove the steps that only existed on the branches you flattened, and any Step id your Notify messages or prompts read from them (`recheck`, `suite-fixed`, `merge-fixed`). A message that read `{{ recheck.verdict }}` reads `{{ review.verdict }}`, the review's last Pass.
5. Check it on the Workflows page: a file that is not valid version 2 says where and why, and a version 1 file that uses a Guard or a Repeat says to use version 2.

What `trivial.yaml`, `small.yaml` and `breakdown.yaml` changed in behaviour is named in their head comments. For `trivial.yaml`:

- A `fix` verdict in the review's second Pass runs the fixer a second time, where the version 1 file stopped after the recheck.
- After a Pass 2 review that is not clean, the full test suite no longer runs: the old `suite-fixed` ran whatever the recheck said.
- Notifications no longer quote `fix.outcome`, `recheck.verdict` or `suite-fixed.outcome`.
- A Pass 2 review that returns `needs_info` and is carried on unanswered sends "the review waits on your decisions", where the old file sent its report-fixed-left message.

`small.yaml` has the same four, and also sends a Notification when you answer `no` at its Gate, which it did not before.
`breakdown.yaml` has the same four, sends a Notification when you answer `no` at either of its Gates, runs no suite after a review that waits on your decisions (the old `suite-unreviewed` did), and ends right after its Combine step where a Child Task was Cancelled, with no review and no suite; see [breakdown.yaml](#breakdownyaml).

## Before you start

The examples are not self-contained. Before a first Run:

1. **Install the skills they call.** Their Agent steps run `mattpocock-skills:triage` and
   `mattpocock-skills:implement`, from the `mattpocock-skills` Claude Code plugin in the official
   marketplace. Install it in Claude Code with `/plugin install mattpocock-skills@claude-plugins-official`.
   Without it, those steps fail.
   For `breakdown.yaml`, also copy the three skills in [`skills/`](skills/) (`breakdown-grill`,
   `breakdown-spec` and `breakdown-tickets`) to `~/.claude/skills/`, each as its own folder.
2. **Set the skills up for your repository.** `/triage` reads how your repository's issue tracker
   and labels are set up. Run `/setup-matt-pocock-skills` once in a Claude Code session in the
   Project's checkout.
3. **Labels need no setup.** `bug`, `enhancement`, `needs-triage`, `needs-info` and
   `ready-for-agent` are cdeck's own Labels on the Task: Task steps add and remove them in cdeck,
   so nothing is created in the repository and nothing is written to the Issue's labels.
4. **Fill in your checks and toolchain.** In `trivial.yaml`, `small.yaml`, `breakdown.yaml` and `implement.yaml`,
   replace the placeholders of each commented `verify:` block with your Project's lint and format checks and the folders
   they run in, and uncomment it. Without it cdeck itself runs no check after the Agent. Their `python` and `node`
   Grants are examples for those toolchains: replace them with what your Project needs, in the steps' `grants:` too.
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

Each Track Workflow's `implement`, `review` and (in breakdown) `grill` step has an `escalate` outcome, wired to
[`assess:`](spec.md#assessments-adr-0061). Its output names the Effort or Kind it needs and a reason.
It gives only the parts it revises, and cdeck works out the Track again ([Tracks](tracks.md#setting-and-changing-an-assessment)).
The `reason` field is required by the declaration, so the prompts say that and the parts it revises
only matter when escalating.

## Models

A step with no `model:` takes the Default model, which may be the most expensive one, so the
examples choose where it matters:

- The steps that implement (`implement` in `trivial.yaml` and `small.yaml`, `build` in
  `implement.yaml`) run on Sonnet at [Thinking level](spec.md#steps) `high`, which writes code from a settled Task or brief well enough. See [The author's own check](#the-authors-own-check).
- The `suite` steps run on Haiku: they only run the tests and report.
- The `describe` steps run on Haiku too: they only write a text from the diff and the history.
- The `review` steps (Pass 2 of the Repeat in `trivial.yaml`, `small.yaml` and `breakdown.yaml` included) run on Opus, and so does the Spec reviewer they start, as the
  Spec review finds the wrong behaviour. The Standards reviewer runs on Sonnet: in the
  retrospective of T-670 a Standards review on Opus cost an estimated $1.44, against $0.24 on Sonnet.
- The `fix` steps keep the Default model.

A model chosen at Dispatch overrides all of these, except on a step with [`keep_model: true`](spec.md#keeping-a-steps-model-adr-0078), which none of the examples has.
The steps that implement commit as soon as the tests their change affects pass, before any review,
and again after each round of fixes, so that a step stopped at its time limit leaves its work on the
branch. Each of them that changes files (`implement` and `fix` in `trivial.yaml` and `small.yaml`, `fix` in
`breakdown.yaml`, `build` in `implement.yaml`) also runs, before it returns, the lint and format checks that
the repository itself defines (in its CI or its documentation), fixes what they find and commits, so that CI
does not refuse the Merge for them. The prompts name no tool, so the Workflows suit any Project. The report-only
`suite` steps do not.

## The author's own check

The Agent that writes the code in `trivial.yaml`, `small.yaml` and `implement.yaml` checks its work before it returns. It reads its own diff against the merge-base: every point of the Task and its brief with the test that would fail if the code were wrong, what each changed function can get wrong, text the change made false, the repository's written standards (`CLAUDE.md` and `AGENTS.md` and what they point to), and anything nobody asked for, which it removes. It fixes what is really wrong, commits, and lists it in the output `checked`. Its prompt also names [`{{ your_words }}`](spec.md#your-words).

Where it changed a page, it then looks at it at phone and desktop size, the way the repository documents, leaves the app built and puts the commands that show each page and state in the output `pages`, which is empty otherwise. An `implement` Child Run puts those commands in `summary` too, as only that reaches the Parent Run. The check is no review: `trivial` and `small` still have a review by a fresh Agent, and `implement` still has none.

## triage.yaml

The Workflow for Triage. A read-only `/triage` Agent step returns `outcome`, `category`,
`comment`, `kind`, `effort`, `areas` and `reason` as structured output. It changes nothing: it
proposes. It declares `assess:` on the `routed` outcome, so a routed Task is assessed, its Run ends as
Completed, and the Workflow of the Track the Project's rules give the Assessment begins as a new Run,
approved by your original Dispatch or label (see [Tracks](tracks.md#what-approves-the-next-run)). A
Track whose Workflow is `human` begins no Run, sets `ready-for-human` and notifies you. Its prompt
lists the Project's Kinds and Areas with `{{ kinds }}` and `{{ areas }}`; it only describes the
Task, and the Project's Tracks decide where it goes.

Its other outcomes:

- `needs_info`: the Run is [Asking](using.md#asking): you are asked the questions in `comment` in
  cdeck, each with a recommended answer. Your Answer runs the step again, and the rest of the
  Workflow acts on what it returns then. Carry on without answering and a Condition on `category`
  adds the Label `bug` or `enhancement` to the Task, a Task step removes `needs-triage` and adds
  `needs-info`, another adds the questions to the Task as a Note, a Notify step tells you, and the Run is
  Completed.
- `wontfix`, `blocked`: a Notification only.

To answer the questions later, add a Note to the Task (or edit its text) and Dispatch the Workflow
again: the new Run holds the questions and your answer. A Run that has Completed leaves the Task
free for it.

## triage-local.yaml

[`triage-local.yaml`](triage-local.yaml) is `triage.yaml` with the Agent step replaced by one
[Model step](spec.md) on `backend: local`: one call to a small local model, with no tools and no
`/triage` skill, so it reads the Task's text, plus a little local context: the Project's other open Issues (those of Linked Tasks only: Local Tasks are not listed) and its latest commits (`{{ open_issues }}` and `{{ commits }}`, see [Context for Model steps](spec.md#context-for-model-steps)). The model may list the numbers of open Issues that look like duplicates in an `overlaps` field, which the Notify messages of wontfix, blocked and other outcomes show, and which a routed Task adds to the reason as `Overlaps open #12, #34.` (the `overlaps` key of `assess:`); it is advisory and never picks a Kind, an Effort or an outcome. Its prompt comes from
[Local models for triage](../research/local-triage.md), reworded to fit any Project, and its output schema, `ask:` and
`assess:` rules and branches are the same as `triage.yaml`'s: its prompt uses `{{ kinds }}` and
`{{ areas }}` and its `kind` field has no `enum`, so it is offered every Kind of the Project. Set up a Backend named `local` first
([Backends](../setup.md#backends), and Ollama at `Nice=10`); until then the file is invalid and
the Workflows page says so.

What differs from `triage.yaml` in use:

- A failed local call (Backend not answering, the time limit, an answer that doesn't fit the
  schema, a prompt too long) is [followed once by a call on Claude](spec.md#fall-back-to-claude),
  with Haiku unless you chose a Claude Code model at Dispatch.
- Local calls are counted by their own cap, one at a time by default, and wait for no Claude step.
- **An Assessment it gives waits for you.** The Task gets the Assessment and the reason, the Run
  is Completed, and no follow-on Run begins, even when your Dispatch of Triage was the Approval. That
  holds for an Assessment given by the Claude fallback as well. `▷ Run` on the Card then begins the
  Workflow of the Task's Track ([Tracks](tracks.md#what-approves-the-next-run)).
- It cannot tell that a Task is a duplicate or already built, and how often it is right depends on
  the model you run. The research found `gemma4:e4b` right on 80% of 15 of cdeck's own Issues, with
  an earlier wording of the prompt, so read its Assessment before you Dispatch it.

## trivial.yaml

[`trivial.yaml`](trivial.yaml): the `/implement` Agent step runs at once in the Task's Worktree, with
no Gate. The Agent commits what it changed to the Task's branch whatever the outcome, and never
pushes, so you can open a Pull request. It may return `needs_info`, and the Run is then Asking, or
`escalate` with an `effort` (`small` or `large`) or the `human` `kind`, and a `reason`. When it is `done`, a fresh
Agent reviews the work, as an interactive Session's orchestrator would
([ADR-0045](../adr/0045-workflow-reviews-are-an-orchestrator-that-runs-the-two-axis-review-and-briefs-one-fixer.md)):

1. **`review`** is a read-only Agent step (model Opus, the `python` Grant, 30 minutes and 5 USD) that
   runs the skill `mattpocock-skills:code-review`: Standards on Sonnet and Spec on Opus, from the
   merge-base of the branch with the default branch, and the Task's text as the spec. It then reads
   the code behind every finding and marks it `fix` (a real defect against the spec or a documented
   standard, or a cheap smell in the changed code), `reject` (a false positive, something tooling
   enforces, or outside this Task) or `defer` (a real problem outside this change), with a reason.
   It changes nothing. Its output has `verdict` (`clean`, `fix` or `needs_info`), `brief` (the agent
   brief for one fixer, covering only what is marked `fix`), `judgement` (every finding with its
   axis, mark and reason), `standards` and `spec` (the two reports, kept apart) and `questions`
   (each with a recommended answer). `needs_info` makes the Run Asking. Carrying on without an answer leaves
   the verdict `needs_info`, so nothing is fixed or merged and a Notify says the review is waiting on
   your decisions, with the questions; **Go with recommended** is an Answer, and runs the step again
   with it, so it then ends `clean` or `fix`. A finding never changes the Task's Track.
2. Where the verdict is `fix`, a **`fix`** Agent step (the Default model, 60 minutes and 10 USD)
   works from the review's `brief` alone, commits without pushing, runs only the tests its change
   affects, and returns `fixed`, `partial` or `needs_info`. There is no Gate before it. The `review`
   and the `fix` are one Repeat step, `polish`, of at most two Passes, with `until` on the review's
   verdict being `clean`. Pass 2 is the same `review` step again: its prompt says, by `{{ polish.pass }}`,
   to confirm each item of the brief the fixer was given (`{{ review.brief }}` and `{{ fix.summary }}`
   read as of Pass 1) and to judge what is new. A review that is `clean` ends the Repeat at once.
   **A change from the version 1 file:** a `fix` verdict in Pass 2 runs the fixer a second time, where
   the old file stopped after the `recheck` and fixed nothing more. The Repeat is then spent, a
   Guard on it ends the Run Completed with "Nothing was merged: finish it in a Session on this
   Task", and the second fix is not reviewed.
3. A **`suite`** Agent step (model Haiku) runs the repository's full test suite once, as the steps that implement
   and fix run only the tests their change affects. It repairs nothing. It runs once the Repeat ended
   with a `clean` review, in whichever Pass. Where it returns `not_run`, its `fails_on` fails the step
   and the Run, so it shows under **Needs you** and you can **Retry from** `suite`. Where it returns
   `failed`, a Guard on it ends the Run Completed, with a Notification and nothing merged: finish it
   in a Session on the Task.
4. A read-only **`describe`** Agent step (model Haiku, no Grants, 10 minutes and 1 USD) then writes the
   Pull request's description with the skill `mattpocock-skills:pr`, from the branch's diff, the Task
   and `{{ history }}`: what was built, the evidence, what the review found and what was fixed. If it
   fails, the Run goes on, and the description has the summaries of the steps that changed files
   ([spec](spec.md#writing-the-pull-requests-description-adr-0067)). A copy of the file from before
   this step can take it as it is; put it right before the Merge step.
5. A [Merge step](spec.md#merging-adr-0042) follows only where the last review was `clean` and the
   suite `passed`, and a Notify step after it. The step merges the Task's Pull request if the
   Project's **Let Runs merge without you** is on, and is Skipped (the Task waits To review as
   before) if it is off, so a copy of the file merges nothing until you turn it on. Where the Run stops
   before the Merge step, as after a `failed` suite, a Guard's Notification says that nothing was
   merged and you finish it in a Session on the Task. A `not_run` suite fails the Run instead (item 3).

   The Merge step turns on [fixing failed checks](spec.md#merging-adr-0042) (`fix_checks:`, ADR-0048)
   with the default rounds and the `fix` step's grants. See [Fixing failed checks](#fixing-failed-checks).
   It also has `resolve: {}`: see [Resolving Conflicts at the merge](#resolving-conflicts-at-the-merge).

`trivial.yaml` is a `version: 2` file ([ADR-0063](../adr/0063-workflow-version-2-adds-guards-and-a-bounded-repeat.md)):
a flat list of `implement`, `polish` (the Repeat of `review` and `fix`), `suite`, `describe`, `merge` and
`report-merged`, with a Guard on `implement`, on `review`, on the Repeat and on `suite` where the
version 1 file branched to a Notify step. Where the work was `blocked`, escalated (and the Track stays) or
has questions, a Guard on `implement` ends the Run, Completed, with a Notification that says how it ended,
and none of the rest runs; an escalate that moves the Task is assessed first, as before. The Notify step after the Merge step is the same whether it merged or was Skipped, so
it says the Pull request was merged if the Project lets Runs merge, and otherwise that it waits for
you; it reads no output of the Merge step. A model chosen at Dispatch overrides the models of the
implement, review, fix, suite and describe steps as of every Agent step that doesn't keep its model (see [Models](#models)). To trust `trivial` less, pick a Workflow with a
Gate.

## small.yaml

[`small.yaml`](small.yaml): a read-only `brief` Agent step writes an agent brief, which may ask you
questions (`needs_info`). The brief starts with a `Goal`, one or two sentences on what is different for whom
afterwards, and ends with `Out of scope`; where the Agent can't tell what the Task is for, it asks. The Run then stops At a Gate and asks whether to note the brief and
implement it. Answer `no` and nothing is written: the Run is Completed. Answer `go` and a
Condition on `category` adds the Label `bug` or `enhancement`, a Task step removes
`needs-triage` and adds `ready-for-agent`, another adds the brief to the Task as a Note, and then the `/implement` Agent step runs with the brief
in its prompt through `{{ brief.brief }}`; it commits what it changed to the Task's branch whatever
the outcome, and never pushes. Its prompt says not to run `code-review`.
`/implement` may return
`needs_info`, so the Run is Asking (carry on without answering and the Notify step only reports
it), or `escalate` to `large` or `human`.

`small.yaml` is a `version: 2` file ([ADR-0063](../adr/0063-workflow-version-2-adds-guards-and-a-bounded-repeat.md)),
a flat list: `brief`, `approve`, the Label and Note steps, `implement`, the Repeat `polish`
(`review`, `fix`), `suite`, `describe`, `merge` and `report-merged`. Each "tell you and stop" is a Guard on the
step before it: the brief's questions, a `no` at the Gate, an `/implement` that is not `done` (its
`assess:` is applied first, so an escalate still changes the Track), a review waiting on your
decisions, a review still `fix` after both Passes, and a suite that `failed`. A suite that was
`not_run` fails the Run instead, so you can Retry it. A Gate's two answers are no fork here, so `no`
is a Guard too.

When `/implement` is `done`, the review and the fix are those of
[`trivial.yaml`](#trivialyaml) ([ADR-0045](../adr/0045-workflow-reviews-are-an-orchestrator-that-runs-the-two-axis-review-and-briefs-one-fixer.md)),
with the same prompts and output and the same limits, as a Repeat of at most two Passes. The
one difference is the spec: the `review` checks the work against the Task's text
and the agent brief you approved at the Gate (`{{ brief.brief }}`), so what you approved is checked
against what was built. The `fix` step still sees only the review's `brief`. In Pass 2 the same
`review` also confirms each item of the brief the fixer was given. A merge needs the last
review `clean` and the suite `passed`.

What differs from the version 1 file, which you can read in git history:

- Answering `no` at the Gate sends a Notification, "nothing was noted or implemented"; it sent none.
- A review in Pass 2 that still says `fix` runs the fixer a second time, which the old `recheck`
  never did. That second fix is not reviewed: the Run ends with "finish it in a Session on this
  Task".
- The full test suite is not run after a review that did not end `clean`, and there is one
  Notification for each way to stop instead of one for each path. The Notification no longer
  carries `fix.outcome` or `recheck.verdict`.
- The steps `ready`, `decide`, `implemented`, `reviewed`, `recheck`, `suite-fixed`, `rechecked`,
  `tested`, `merge-fixed` and the `report-*` steps other than `report-merged` are gone.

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
3. On `go`, a Task step adds the spec as a Note on the Task. The spec stays a Note: it lives only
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
   - The Repeat `polish` (`max: 2`, `until` the review's `verdict` is `clean`) holds `review` and
     `fix`. The read-only `review` Agent step checks the combined branch against the `spec` output
     and the children's summaries, and returns a `verdict` (`clean`, `fix`, `needs_info` or
     `escalate`, to `human`), a `brief` for one fixer, a `judgement` of every finding and the
     Standards and Spec reports. It is the orchestrator of [`trivial.yaml`](#trivialyaml): it runs
     `code-review` and marks each finding `fix`, `reject` or `defer`. A `clean` verdict ends the
     Repeat at once. On `fix`, the `fix` Agent step, which changes files, fixes the `brief` in one go
     on the combined branch and commits. It may ask you, and reports `fixed` or `partial`. In Pass 2
     the same `review` reviews the fixed branch and also confirms each item of the brief the fixer
     was given; one that still says `fix` runs the fixer a second time, and the Repeat's Guard then
     ends the Run, nothing merged. A review waiting on your decisions (`needs_info` carried on
     unanswered, or an `escalate` that leaves the Track as it was) ends the Run with its Guard.
   - A `suite` Agent step runs the repository's full test suite once on that branch, after the last
     fix, as the Child Runs run only the tests their change affects. It reports failures and repairs
     nothing, and runs only after a `clean` review. A suite that was `not_run` fails the Run, which
     you can Retry from `suite`; its Guard ends the Run Completed where the suite `failed`, and you
     finish it in a Session.
   - A `describe` Agent step writes the Pull request's description, as in
     [`trivial.yaml`](#trivialyaml), with the Child Tasks built, those left out and the Conflicts an
     Agent resolved, which `{{ history }}` tells it.
   - A Merge step merges the Pull request of the combined branch, which the Guards before it leave
     only where no Child Task was left out, the last review was `clean` and the suite `passed`, and
     only if the Project's **Let Runs merge without you** is on: otherwise it is Skipped and you
     merge or open the Pull request yourself.
   - The `tell-merged` Notify step says the Pull request was merged if the Project lets Runs merge,
     and otherwise that it waits for you. Each other ending is a Guard's Notification, which says
     nothing was merged and names the branch.
   - The Merge step has `resolve: {}` and `fix_checks:` too, as in `small`.

The Gate messages use no template filters, so they can't count the list.

What differs from the version 1 file, which you can read in git history:

- Answering `no` at the spec Gate or the plan Gate sends a Notification; it sent none.
- Where a Child Task was Cancelled, the Run ends after the Combine step: the old file reviewed the
  branch and ran `suite-left-out` before telling you.
- A review in Pass 2 that still says `fix` runs the fixer a second time, which the old `recheck`
  never did. That second fix is not reviewed: the Run ends with "finish it in a Session on this
  Task".
- The full test suite is not run after a review that did not end `clean` (the old `suite-fixed`
  and `suite-unreviewed` were), and there is one Notification for each way to stop instead of one
  for each path. The Notifications no longer carry `fix.outcome`, `recheck.verdict` or
  `suite-fixed.outcome`.
- A Pass 2 review that returns `needs_info` and is carried on unanswered, or `escalate` that leaves
  the Track as it was, sends "the review waits on your decisions", where the old file sent its
  tell-fixed-left message.
- The steps `spec-decided`, `plan-decided`, `reviewed`, `tested`, `recheck`, `suite-fixed`,
  `rechecked`, `fixed-tested`, `merge-fixed`, `suite-left-out`, `suite-unreviewed` and the `tell-*`
  steps other than `tell-merged` are gone. `told` stays, as the Condition its Guard is on, and
  `polish` is new.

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
