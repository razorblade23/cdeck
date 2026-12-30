# A step can say when it runs, and a Repeat's last Pass can end at its check

Status: accepted. It amends [ADR-0063](0063-workflow-version-2-adds-guards-and-a-bounded-repeat.md).

Some steps are needed only sometimes. The one that made this urgent is a Page check inside the review loop: an Agent that uses the changed pages, which is worth its cost only where the review says a page changed. A Condition can't say that there. Its value must come from a step certain to have run, its branches nest, and a Repeat's `until` can't name a step inside one.

- An Agent, Model, Gate, Task or Notify step of a version 2 file may say `when: { value: <step>.<field>, in: [...] }`. The value is an `enum` field of an earlier step, or a Repeat's own `pass` or `met`.
- Where the value doesn't match, or its step has no output yet, the Step is Skipped with that reason and the Run goes on. Its Guard, `ask` and `assess` aren't read.
- The value is that of the latest output of the named step in any Pass. Later steps may name a step that has `when`, and read its latest output, or nothing.
- A step with `when` isn't certain to run. So it is not what a Merge step needs before it, nor a Delegate step's `tasks` or `approved_by`, and a Gate with `when` doesn't stand between a list and the Tasks made from it.
- A Repeat's `until` may be a list of `{value, in}`, all of which must match, each read the same way, with a step that has no output counting as matching. It is checked once the last step it names has succeeded or was Skipped. A single `until` is read by the same rule; it differs from before only where its step has `when`. With `last_pass: check_only`, a Repeat whose `until` doesn't match in the last Pass ends at that check with `met: false`, and the rest of the Pass is Skipped. So the last thing done is a check, not a fix nobody looks at.

## Considered Options

- **A Condition with looser references** (its value may come from a step that may not have run): it still nests, and every file check that rests on "certain to have run" would need a second reading.
- **A Page check that always runs and copies the review's verdict** where there is nothing to look at: it pays for an Agent to say nothing, and lets a step repeat a verdict it didn't reach.

## Consequences

- A step's `when`, a list in `until` and `last_pass` are changed in the file. The Workflow editor shows them and has no field for them.
- A file without these behaves as before, and a version 1 file with them is refused.
