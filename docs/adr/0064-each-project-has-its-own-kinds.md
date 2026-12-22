# Each Project has its own Kinds

Status: accepted, built (T-950). Amends [ADR-0061](0061-triage-assesses-and-a-projects-tracks-route.md).

ADR-0061 kept Kinds in one list for all Projects, in Settings, and Areas and Tracks on each Project. But each Project has its own sorts of problems and its own implementers: a Kind added for one repository was offered to Triage in every other, where it had no Track and only blurred the choice, and its one description had to fit them all.

So Kinds are a list on the Project too, as Areas are: ordered, saved whole with the Project, edited in Edit project by you alone. The list in Settings and its API are gone. Everything that reads Kinds (what Triage and an Escalate are offered and may set, the Card, the Tracks) reads those of the Task's Project.

- **`technical` and `human` stay built in**, first in every Project, because the fixed `human` Track and a new Project need them. Their descriptions can be changed per Project; one you never changed follows the shipped default.
- **In use is per Project.** A Kind can't be removed while a Task or a Track of that Project has it. What another Project does with the name doesn't matter.
- **A Workflow file may name several Projects**, so an `enum` written by hand for `assess.kind` may hold the Kinds of any of them, as one for `assess.areas` does, and a Run is offered only those its own Project has.

## Considered Options

- **One list, with each Project choosing which it uses**: a description would still have to fit every Project, and there would be two places to edit.
- **A shared list plus Kinds of a Project's own**: two sources for one name, with a rule for which wins.
- **Efforts per Project too**: they are an order of size, the same everywhere, so they stay fixed.

## Consequences

- Moving over: every Project, archived ones too, gets a copy of the whole old list, in its order and with its descriptions, so no Task's Assessment or Track changes. You then remove what a Project doesn't need.
- The same name may mean different things in two Projects. A Kind wanted in several is added in each.
