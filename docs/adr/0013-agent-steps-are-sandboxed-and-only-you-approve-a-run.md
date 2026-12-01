# Agent steps are sandboxed, and only you approve a Run

A Run reads Issue text that strangers may have written, with nobody watching, so cdeck assumes that text can fully steer the Agent. An instruction to the Agent never counts as a barrier, and a Dispatched Run is held to the same rules as a triggered one.

Only your Approval lets a Run begin: your Dispatch, or, for a Trigger, a label that GitHub shows your `gh` login added and that cdeck didn't add itself. The Run gets the Issue's title, body and visible Comments, each Comment with its author and invisible HTML comments removed. It is refused if any of that text was edited between your label and cdeck reading it, and keeps that copy once begun.

An Agent step is contained by Claude Code's built-in sandbox for shell commands and its own permission rules for everything else, and fails if the sandbox can't start. It has what its Workflow file grants over a restrictive default, and neither the repository nor your Claude Code settings widen that. It gets the Issue's text from cdeck, no GitHub access, no credentials beyond the Claude login, no reading outside its directory apart from what Claude Code needs, and no network or web access unless granted. A step that may not change files writes only to temporary space, and no step writes the Agent's configuration in its directory. A time and a spend limit always apply.

A file may widen the allowed commands, network domains, read-only paths that expose no credentials, web tools and the limits. It can't turn the sandbox off or run a command outside it, bypass permissions, add MCP servers, hand a step credentials or remove the time or spend limit.

## Considered Options

- **Trusting text you read first**, with instructions to the Agent: nothing to build, but an allowed check command already runs arbitrary code, and the text can change after you read it.
- **A container, VM or sandbox runtime around the whole Agent**: stronger, and what Anthropic advises for fully unattended runs, but it needs your toolchains and Claude login inside and much more to build.
- **Running without the sandbox where it can't start**: works on more machines, but the rules left are not a security boundary.
- **A read-only GitHub token for the step**: skills could read the Issue themselves, but a credential would sit within the step's reach. To be reconsidered if the skills can't work from handed-over text.
- **Approval by any collaborator's label, or any label**: issue templates and bots label strangers' Issues.

## Consequences

- The sandbox covers only shell commands, and the Agent's process as a whole isn't isolated.
- An allowed command can run any code inside the sandbox, and a granted domain can be used to send data out.
- A step that may change files can probably write to the repository's shared `.git`, other branches included.
- Code a Run wrote or committed deserves the review a stranger's pull request would get, and cdeck says so where the Run ends.
- A Workflow may post a comment the Agent wrote without your seeing it, which could mislead or leak what the step could read. A Gate in the file is how you review it. Such a comment notifies nobody by `@` mention.
- Issue steps use only labels written in the file, so the Agent can't choose a label that approves another Run. Labels anything else adds through your login still count as yours.
- Hidden text other than HTML comments can still reach the Agent.
- Resuming a step's conversation puts it under your usual Session permissions, so cdeck asks you to confirm first.
- Much of how Claude Code enforces this is untested and has to be proved before it is relied on.
