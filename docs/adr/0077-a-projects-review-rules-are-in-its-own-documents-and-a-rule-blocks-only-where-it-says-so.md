# A Project's review rules are in its own documents, and a rule blocks only where it says so

Status: accepted (T-1151), not built. Amends [ADR-0070](0070-a-finding-blocks-only-with-a-wrong-outcome-and-every-finding-ends-with-one-disposition.md): breaking a rule that says it blocks is blocking too. It is part of the review ladder (T-920), whose spec will say how it is built.

Projects differ in what a review must look for. Kiro Crew keeps such rules in a file for its reviewers, each with a flag that says whether it blocks and patterns for the files it covers. In cdeck, copies of the shipped Workflows had got lines of their own, naming the Project's documents and the rules to check above all. ADR-0070 also left a gap: a change that breaks a design rule, with no wrong outcome to show and no cheap fix, was neither blocking nor a tidy-up, and would be merged.

**The rules are in the repository's own documents.** cdeck has no rule file and no setting for them. The Agent that writes the code reads the same rules as the one that reviews it. A rule for one part of the code goes into the `CLAUDE.md` or `AGENTS.md` of that directory.

**The shipped prompts say where to look.** The implement step and every code review read `CLAUDE.md` and `AGENTS.md`, at the root and in each directory the change touches, and the documents these point to. Both are named because Claude Code loads the one and Codex the other. A Project's own Workflow file may still add a line.

**A rule blocks only where its document says that breaking it blocks a merge**, in the rule itself or for the section it is in. The reviewer quotes the rule and shows the line of the change that breaks it. Any other rule is a tidy-up at most, unless breaking it also has a wrong outcome.

**Who changes a rule.** You, or an Agent whose Task asks for it, as with any other file and with no extra approval. The review goes by the blocking rules as they were at the merge-base, so a change can't loosen the rule it breaks. Removing or weakening a blocking rule when the Task doesn't ask for that is blocking.

**When the Task or its spec clearly asks for what a blocking rule forbids**, the review asks you. Your Answer settles it for that Run and the later steps are given it ([ADR-0076](0076-what-you-say-during-a-run-reaches-every-later-step-that-judges-or-fixes.md)). The rule stays as it is until someone changes it.

## Considered Options

- **A rule file for reviewers**, as Kiro Crew has: a second copy of what the documents say, which the author of the code never sees. Theirs grew from 24 to 41 rules, with no measured effect.
- **Rules in the Project's settings in cdeck**: they would not be versioned with the code they are about, and a Session or an Agent outside cdeck wouldn't see them.
- **No rule blocks beyond ADR-0070**: of 180 findings kept in past Runs, 44 were about written standards or smells, and none needed more. But those Runs were of two Projects, and the gap is there for a rule whose damage shows only later.
- **Every written rule blocks**: nearly all of those 44 were duplication, wording or test code. Each would again cost a fix and another review, which ADR-0070 ended.

## Consequences

- Nothing changes for a Project that marks no rule.
- It is prompt text: whether a rule is broken, and whether a document says that it blocks, is the reviewer's reading. You can overrule it at the Gate as any blocking finding.
- A blocking rule that a change adds doesn't bind that change, only the next ones.
- Not tried on the replay set.
