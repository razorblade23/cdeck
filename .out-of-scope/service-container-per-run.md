# A copy of a service container for each Run

cdeck does not start, stop or hand out the services a Run tests against, such as a headless Kodi, a database or a test backend. A Run reaches a service that you or your compose file runs, at the fixed `IP:port` a Grant names.

## Why this is out of scope

Two Runs that use one service at once can disturb each other. A Project can prevent that without anything from cdeck: the service takes one Run at a time, starts clean for each, and tells the others to wait. `docs/workflows/spec.md` shows how, under "Sharing a service between Runs".

The Project that this request came from already does so for its Kodi and its test backend. When this was decided, no Run there was found to have failed or waited because another held them, though only one Run had got as far as its Kodi check.

A copy for each Run would cost cdeck, and every user, a good deal:

- **Access to a container engine.** Starting containers through a rootful Docker daemon is equivalent to root on the machine, so cdeck would hold that power and have to decide what a Workflow file may start with it.
- **A lifecycle to own:** what happens to a container while a Run waits at a Gate, is Retried or Cancelled, or when cdeck restarts, and who clears what is left over.
- **Addresses that change.** A Grant names a fixed `IP:port`. A copy for each Run needs an address of its own, given to the Grant, the MCP servers and the prompts.
- **More than one container.** A service often needs others, as that Kodi needs a whole test backend, so a copy is a compose stack for each Run, with the memory that takes.

What the recipe leaves is waiting: Runs that need the same service take turns, and a step spends its own time limit while it waits.

## When to look at it again

- Runs often wait for, or fail on, a service that another Run holds.
- A Project needs a service that can't be reset between Runs, or can't be made to take one Run at a time.

## Prior requests

- T-1044: "Give each Run its own copy of a service container"
