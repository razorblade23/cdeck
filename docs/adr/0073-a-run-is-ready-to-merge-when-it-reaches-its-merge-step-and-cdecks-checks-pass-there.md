# A Run is ready to merge when it reaches its Merge step and cdeck's checks pass there

Status: accepted (T-1101). Amends [ADR-0042](0042-cdeck-merges-a-pull-request-by-your-press-or-a-merge-step.md) and [ADR-0070](0070-a-finding-blocks-only-with-a-wrong-outcome-and-every-finding-ends-with-one-disposition.md). Amended by [ADR-0074](0074-a-change-to-what-a-user-sees-gets-a-page-check-by-an-agent-that-uses-the-pages.md): a Run whose pages couldn't be seen stops at the same Gate. Amended by [ADR-0075](0075-a-reviews-findings-are-a-list-in-its-output-that-cdeck-reads-and-never-keeps.md): you mark single findings at the Gate, and your note is only the reason. [ADR-0079](0079-an-agent-updates-your-workflow-copies-by-a-guide-and-old-files-keep-working.md) says what this means for files written before it. It is part of the review ladder (T-920), whose spec will say how it is built.

A Run that Completed looks the same whether its work is good or its test suite failed: both wait under To review, and the Merge dialog says nothing about the Run. In our past Runs, 31 Completed with a failed or missing suite or with blocked work, and 12 branches were merged by hand after their suite had failed. Three bug Tasks came from that.

**The verdict.** A Workflow already says where its work is good, by where its Merge step stands (ADR-0042). So a Run is **ready to merge** when it reaches that step and cdeck's own checks pass there. cdeck makes them even where it then merges nothing: in a Project with no GitHub repo, or with "Let Runs merge without you" off. A Run that ends before the step is **not ready to merge**, with the reason. A Workflow with no Merge step, and work done in a Session, are **not judged**. The verdict holds for one commit, and a later commit ends it.

**What counts:**

| Fact | Counts |
| --- | --- |
| The last review is clean, or you overruled what it left open | yes |
| The full test suite passed on the very commit to be merged | yes |
| The Verify commands passed | yes |
| Nothing uncommitted, no commit since, no Conflict | yes |
| The review saw the very last commit | no: a tidy-up fix may follow it (ADR-0070), so the commits since are shown |
| The description matches the diff | no: it is written from the diff at the end, and its failure stops no Run (ADR-0067) |
| The default branch moved on without a Conflict | no: shown, not tested again (ADR-0068) |

**What code checks.** Everything about commits, uncommitted work, Conflicts and Verify commands, and that the review and the suite ran. An Agent is believed on two words only: the review's verdict and the suite's outcome. Two optional keys of the Merge step name them, as each Project names its own Steps:

```yaml
- id: merge
  type: merge
  reviewed: review.verdict
  tested: suite.outcome
```

- `tested`: that Step must have begun on the commit to be merged and left the branch there. Otherwise the Run is not ready and nothing is merged.
- `reviewed`: the verdict is shown, with how many commits came after it.
- Without them a file works as before, and you are told that it names no review or no tests.

**A check that didn't run is never a pass.** The suite is `passed` only if everything the repository documents ran, else `not_run`, naming what is missing. Only you leave a part out, by writing that in the Workflow file. A Project with no tests leaves the Step out: its Run can be ready, and you are told that no tests ran.

**You overrule a review at a Gate.** Where the review still blocks after its last Pass, the shipped `small` and `breakdown` add the Note with the open findings and stop at a Gate:

- **wrong**: the findings are rejected, and the Run goes on to the suite and the Merge step.
- **defer**: each becomes a Task, and the Run goes on the same way.
- **stop**: the Run ends and nothing is merged.

Where findings need different answers, you mark them one by one at the Gate (ADR-0075). Your Answer is the record, and no Agent can give it.

Your Answer counts also where the last review says that the work still blocks and its list has no open blocking finding, so that there is nothing to reject or defer: the review then holds as overruled. cdeck makes no further check on what the review returned.

**Where you see it.** On the Desk, a Run that is ready to merge stays under To review, in green. One that is not, and that reached a Step that changes files, is listed under Needs you with its reason, unless you ended it by your Answer at a Gate. One that was not judged stays under To review, with no colour. The Run page and the Merge dialog show one short list: review, tests, Verify commands, commits since.

**You can still merge.** Where the Run is not ready, the Merge dialog gives the reason first and its button says **Merge anyway**. You type no reason. cdeck adds a Note to the Task that says what you merged past.

## Considered Options

- **A Step where cdeck runs the suite and reads its exit code**: stricter, but it can't find the command or run a flaky test again. In 41 past suites reported as passed, everything that ran had passed. The one fault was a suite called passed though two of its parts couldn't run, which the rule on `not_run` answers.
- **Guessing the review and the suite from the Guards**: no new keys, but it could stop Workflows that merge well today.
- **Testing again when the default branch moved**: 7 of 24 branches lacked newer commits when merged, and no later defect we know of came from it.
- **Judging a tidy-up fix by the files it touched**: comments, names and behaviour are in the same files.
- **Refusing the merge**: ADR-0042 gives you the last word.
- **Asking for a reason**: in Kiro Crew's records 98% of overrides were written by the change's own author.
- **Ending the Run at a review that still blocks, with no Gate**: the suite would not have run, so a merge by hand would be untested.

## Consequences

- Today the suite step may commit, and the Merge step takes that commit as the Run's own. `tested` closes this.
- A deferred finding can't be made with the `create` of a Task step: that makes Child Tasks, and an open one would keep the merged Task from being finished.
- With the Gate, a Run whose review doesn't end clean waits for you instead of ending by itself.
- Needs you and To review got new meanings in the Glossary.

## Addendum (T-1166): `trivial`, and a list in `reviewed`

- `trivial` gets the same review loop and the same Gate as `small`, not only `small` and `breakdown`: ADR-0074 sends a page nobody could see to that Gate. A `trivial` Run still asks nothing when all goes well.
- `reviewed` takes one value or a list, and each must hold, so that the Page check counts too:

```yaml
  reviewed: [review.verdict, page-check.verdict]
  tested: suite.outcome
```

## Addendum (T-1167): a Retry tests a moved branch again

A Retry of a Failed Merge step accepts the branch as it stands, but never stands in for the tests. Where the branch has moved since the step named by `tested` left it, the Retry goes back to that step. It and the Steps after it run again as new records, so that a Gate between them asks again. The earlier records are kept, marked as replaced, so that what was done, spent and answered stays on the Run page. A record set aside says nothing of the work any more: its findings and your overrulings do not count, so that an Answer you gave before never overrules what a new review finds.

- "Moved since" is measured from where the tested step's last Attempt left the branch. A commit that step made itself is therefore not a move, and the Retry fails again: going back would give the same commit, and the same step, once more.
- A commit of the Merge step's own (`resolve`, `fix_checks`) is a move only where no Verify command passed on it and the step failed as not tested.
- Where the tested step is inside a Repeat, or Child Runs were begun or combined after it, it is not run again, and the Retry fails with words to merge by hand. A Pass can't be run a second time, nor Child Runs begun again.

