# A finding blocks only with a wrong outcome, and every finding ends with one disposition

Status: accepted (T-1095). Amends [ADR-0045](0045-workflow-reviews-are-an-orchestrator-that-runs-the-two-axis-review-and-briefs-one-fixer.md). Amended by [ADR-0071](0071-a-changes-goal-is-part-of-the-text-it-is-judged-against-and-only-you-change-it.md): work nobody asked for blocks too. Amended by [ADR-0073](0073-a-run-is-ready-to-merge-when-it-reaches-its-merge-step-and-cdecks-checks-pass-there.md): you overrule a blocking finding at a Gate. Amended by [ADR-0074](0074-a-change-to-what-a-user-sees-gets-a-page-check-by-an-agent-that-uses-the-pages.md): a design review uses this bar too, not P0 to P3. Amended by [ADR-0075](0075-a-reviews-findings-are-a-list-in-its-output-that-cdeck-reads-and-never-keeps.md): where findings live, and how a deferred one becomes a Task. Amended by [ADR-0076](0076-what-you-say-during-a-run-reaches-every-later-step-that-judges-or-fixes.md): what you said during the Run can be the reason a finding is rejected. Amended by [ADR-0077](0077-a-projects-review-rules-are-in-its-own-documents-and-a-rule-blocks-only-where-it-says-so.md): breaking a rule of the repository blocks where the rule says so. Amended by [ADR-0082](0082-tasks-you-did-not-make-wait-in-intake-until-you-take-them-on.md): the Task of a deferred finding goes to Intake. It is part of the review ladder (T-920), whose spec will say how it is built.

The review of a Run marked findings `fix`, `reject` or `defer`, with no bar for `fix`. Of 49 first reviews that asked for a fix, 19 named only documents, smells or lint, and each cost a fix and a second full review. The fixer had to fix every item, right or wrong, and a deferred finding ended as a line in a Notification.

**The bar.** A finding is **blocking** only if it is one of these:

- **Wrong behaviour**, with a concrete trigger, the path through code the reviewer opened, and a wrong outcome that reaches a user, an operator, data or a security boundary. The change causes it, worsens it or makes it newly reachable. Tracing it by reading is enough; "could" or "might" in any of the three is not.
- **An unmet point of the spec**, quoted, with what the code does instead.
- **A missing or empty test**, where the reviewer names a behaviour the spec asks for and a wrong version of the code that would still pass.
- **A secret or private data** in the diff, always.

The absence of a mechanism (a retry, a lock, a limit) is never a defect by itself: the reviewer shows what goes wrong without it, or the point of the spec that asks for it. The fixer is given the wrong outcome to remove, not a mechanism to add.

**Tidy-ups.** Any other true finding about the change that is cheap to fix, such as a document it made false, a documented standard not followed or a smell, is a **tidy-up**. It never causes another review. It goes into the fix of a blocking finding if there is one. Otherwise one small fix follows the clean review, before the full test suite. As nobody reviews that fix, it changes documents, comments, tests and names, never behaviour.

**One disposition.** Every finding ends as exactly one of **fixed**, **rejected** or **deferred**, with a reason.

- The author never closes a finding against its own work. The fixer answers "fixed" or "disputed", with evidence, and the next review opens the code and decides. Only for a tidy-up does the fixer's word stand.
- Only a finding that meets the bar for wrong behaviour but is older than the change may be deferred. Anything else outside the change is rejected.
- An Agent never defers a blocking finding. Only you may.
- The Run asks you only where the spec doesn't settle something a user would notice, or where fixing a blocking finding would break or exceed the spec. Your Answer gives the disposition. If you carry on without answering, nothing is merged.

**A deferred finding becomes a Task** when the Run ends, merged or not: a Local Task with `needs-triage`, no Assessment, the trigger, path and outcome, and the Task and Run it came from. An open Task that already covers it is named instead. No Run begins on it without you.

The shipped reference Workflows use this bar and these words, and so does a design review, whatever severities its own skill has. A finding that doesn't block and whose fix would change what a user sees is only listed (ADR-0074).

## Considered Options

- **No middle tier**, so that whatever doesn't block is only listed: Kiro Crew does this, because most later bugs whose risk a review had raised and set aside carried a word that did not gate. Here it would leave documents false, the largest group of our findings, and the bar already gives a real risk a way to block.
- **Tidy-ups start another review**, as before: most of the cost of a review loop is reviewing, not fixing.
- **A deferred finding becomes an Idea**: an Idea is your own raw thought, while a finding with a trigger, a path and an outcome is already a unit of work.

## Consequences

- The tidy-up fix is merged unreviewed. Verify commands and the full test suite are what guard it.
- The bar is prompt text. Code can check that the trigger, path and outcome are there, not that they are true.
- A blocking finding still open when the Passes run out has no disposition until you give it one, and nothing is merged.

## Addendum (T-1155)

From Pass 2 on, true wrong behaviour in code that the fix didn't touch, and that isn't dangerous, is **deferred** with the grade `other`, so that it becomes a Task. Dangerous means a security hole, a crash, lost or damaged data, or a removed guard: that still blocks. Without this such a finding had no disposition and would be lost.
