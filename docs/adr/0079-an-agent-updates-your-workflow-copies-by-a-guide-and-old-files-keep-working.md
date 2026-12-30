# An Agent updates your Workflow copies by a guide, and old files keep working

Status: accepted (T-1153), not built. Builds on [ADR-0060](0060-agents-may-submit-workflow-drafts-that-only-you-save.md) and settles what [ADR-0073](0073-a-run-is-ready-to-merge-when-it-reaches-its-merge-step-and-cdecks-checks-pass-there.md) means for files written before it. It is part of the review ladder (T-920), whose spec will say how it is built.

cdeck never rewrites your Workflow files, so a copy of a shipped Workflow keeps the review it had when it was copied. The copies we looked at differ from the shipped files in a sixth to a half of their lines, mostly on purpose: a Project's own tests, Grants, rules and Gates. Others have a review but were never a copy of one shipped file. So neither a merge by machine nor a comparison with the shipped file can bring them up to date.

**A file nobody touches keeps its steps, prompts and review.** Each new part applies only where the file asks for it, by a key, a step or a value its prompt names. One thing reaches every file with a Merge step, the verdict of ADR-0073:

- A Run that ends before the step is not ready to merge, and is listed under Needs you where ADR-0073 says so.
- A Run that reaches it, with cdeck's own checks passed, is ready to merge. If the file has no `reviewed` or no `tested`, the Run page and the Merge dialog say that this Workflow names no review or no tests.
- A Workflow without a Merge step is not judged.

**An Agent updates a copy.** It works in a Session of the Project the file names, and submits one Draft per file. Only you save it.

**`cdeck workflow guide` tells it how.** It prints one document that ships with cdeck, as `cdeck task guide` does, because an Agent in another Project can't see cdeck's own `docs/`. It says what each part does, what a file must add for it, and how to update a copy. It also prints the shipped text of the skills the `breakdown` Workflow uses, since copies of those fall behind in the same way.

**In three groups, each usable without the next:**

1. **Small keys:** `reviewed`, `tested`, `thinking` and `keep_model`. Nothing else in the file changes.
2. **The review loop, as a whole:** its Passes, prompts, list of findings and Gate, with the author's self-check and the Goal in the prompts before it. These depend on each other: an old prompt with the new key for findings would fail its Attempts. So the Agent starts from the shipped loop and puts the Project's own rules, tests and Grants back in.
3. **Extras:** the Page check, and Codex as the main reviewer.

**So that nothing of yours is lost**, the guide has the Agent save the old file first, in a dated folder beside the Workflows directory, because cdeck keeps no history of a file. The Agent then adds a Note to its Task that lists everything of yours it kept, moved or dropped, with the reason. The Draft's reason points to that Note.

**You learn of it** from the release notes, from a page of the public docs with a sentence to paste into a Session, and from the two lines above, which link to that page.

## Considered Options

- **A converter, or a merge with the shipped file**: it can't know which differences are on purpose, and does nothing for a file that was never a copy.
- **Recording which shipped file and version a copy came from**: it wouldn't help the copies that exist, and says little once a copy has changed as much as these.
- **A hint on each file in the Workflows tab**: cdeck can't tell an old file from one that leaves a part out on purpose, so the hint might never go away.
- **A Notification**: those are for work that waits for you, and this doesn't.
- **Not judging a file that names no review or tests**: a Run that stopped at a failed suite would go on looking like a good one, which is what ADR-0073 is there to end.
- **A comparison of the text in the Draft's summary**: useful for every Draft, but not needed for this.

## Consequences

- Update cdeck before the files: an older cdeck refuses a file with keys it doesn't know.
- A Run of an old file can show as ready to merge though its suite step committed something after testing. Only `tested` closes that.
- Someone who reads neither the release notes nor the docs, and has no Merge step in their files, isn't told.
- The guide has to be kept true to the shipped files, as their other documents are.
