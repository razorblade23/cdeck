# Triage reads the code, and may suggest closing a Task

Status: accepted, built (T-1287). Amends [ADR-0061](0061-triage-assesses-and-a-projects-tracks-route.md): a Gate can come before the Assessment is saved, and Triage leaves a Note. Amends [ADR-0084](0084-a-note-has-a-category-and-can-be-superseded.md): there is one more Category, `triage`. [ADR-0032](0032-model-steps-get-context-not-tools.md) still holds for a Model step on a local Backend.

Triage was shaped for a small local model: one prompt, no tools, and a short reason as its only trace. So it could not tell that a Task was already done, that a bug could hardly happen, or that another Task said the same. The next Agent began from nothing.

**Triage is an Agent step that reads the code and changes nothing.** It looks far enough to say what the Task is about, where it lives and whether its claim holds. It neither diagnoses nor designs. The shipped Workflow has a prompt of its own, needs no skill and runs on Sonnet at the Thinking level medium. In a replay of 16 Tasks Haiku judged the Track as well for a fifteenth of the price, but it missed half the duplicates and once took an open Task for done. `triage-local` stays as it is.

**It still only describes.** It always gives a Kind, an Effort and Areas, and the Project's Tracks route the Task. For a bug it also says how likely it is and how much harm it does, each with a reason. It never suggests a Priority: the Tracks rank the work, and a reporter who writes "urgent" must not be able to move their own Task.

**What it found becomes a Note** of the Category `triage`, which the Follow-on Run gets too, as a first look to check and not as fact.

**It may suggest closing a Task, and only you close it.** A **Close suggestion** says that the Task is a duplicate of another, already done, or not worth doing (a bug both rare and nearly harmless; never a feature, which you took on because you want it). The Run waits at a Gate that cdeck adds, and the Card says what is suggested.

- **A Task below this one** in the tree is never what it duplicates, as it is a part of it; one above it can be.
- **Accept** moves the Task to Done with `wontfix`, and writes nothing to GitHub. An open Task it duplicates gets a Note with the closed one's text.
- **Refuse** saves the Assessment that Triage gave, and the Task goes on as if nothing had been suggested.
- **A duplicate that waits in Intake** makes no Close suggestion: you chose this Task and haven't read that one. This Task goes on, and the one in Intake gets a Note.
- **Blocked by another Task** is asked at the same kind of Gate. Accept adds the blocker. The Task goes to its Track either way.

**It can search the Project's other Tasks**, as text files in a read-only folder: the open ones, those with `wontfix`, and those finished in the last 90 days. An Issue you never took on is there by title only.

## Considered Options

- **Running the `/triage` skill**: most of it is talk with a maintainer, reproducing a bug, Labels and briefs, which a read-only Run can't do or later steps do.
- **Triage closes a clear duplicate itself**: saves a press, but a wrong guess would lose work without anyone noticing.
- **Suggesting Done in the Note only**: the Task's Workflow would already be running when you read it.
- **Letting the step call cdeck for other Tasks**: it would open cdeck's API, which can also write, to a step that reads text by strangers.
- **The full text of every Task in Intake**: better at finding duplicates, but text by a stranger that you have not read could steer how your own Task is assessed.

## Consequences

- Triage takes longer and costs more than one call without tools.
- A Task with a Close suggestion waits for you, where before it went on by itself.
- Overlap with an Issue in Intake is judged by its title alone, so some duplicates there are missed.
