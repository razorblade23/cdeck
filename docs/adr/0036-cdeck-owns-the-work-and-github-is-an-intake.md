# cdeck owns the work, and GitHub is an intake

Status: accepted, all built. Amends ADR-0003, ADR-0010, ADR-0013, ADR-0018, ADR-0020, ADR-0023 and ADR-0026. Amended by ADR-0039: a Run on a Blocked Task waits in the Queue instead of being refused. Amended by ADR-0042: Merge, by your press or by a Merge step, is another write to GitHub. Amended by ADR-0061: the `human` Track is reached through the Kind `human`. Amended by [ADR-0082](0082-tasks-you-did-not-make-wait-in-intake-until-you-take-them-on.md): Issues and the Tasks Agents make arrive in Intake.

cdeck was a view on top of GitHub Issues, so a Task was only as capable as its Issue: a Local Task had no labels, no thread and no Workflow that read it, and an Agent preparing work had to write to GitHub. Now every Task carries its own Labels, Notes, Child Tasks, blockers and Claim in cdeck, and Agents reach them through a `cdeck task` command. Issues still arrive by Sync as before.

**No field is written on both sides.** GitHub owns an Issue's title, body, Comments and open or closed state, all read-only in cdeck. cdeck owns everything else about a Task. An Issue's labels, and its sub-issue and blocked-by links to other Issues on the board, are copied once, when it first comes onto the board, and later changes to them on GitHub are ignored. So there is nothing to reconcile.

**cdeck writes to GitHub in three ways only.** A Workflow's Issue step may comment on the Issue, and does nothing else. You may Publish a Local Task as an Issue, after a preview: only its title and body go, and GitHub owns them from then on. You may open a draft Pull request (ADR-0020). A new Task step takes over labelling and creating, and writes to cdeck: Labels, Notes and Child Tasks. ADR-0023's Gate before anything is created still applies to it. A Workflow file that still labels or creates through an Issue step is invalid and says what to change, rather than meaning something new.

**A spec is a Task, and its tickets are its Child Tasks.** A Parent Task is one Card that shows its progress and whether anything inside it needs you or is running. A Child Task has a Card of its own only in Now, where it counts towards the WIP limit, or in Later when its Parent Task is in Done, so that no open work is hidden; otherwise its Parent Task's place decides when it is done. A Task may have several blockers, never in a loop, and is Blocked until all are in Done. That is worked out, not stored, so nobody has to remove a blocker.

**Done no longer depends on an Issue closing.** Sync also moves a Task to Done when the Pull request of its branch was merged. A Parent Task with a Child Task still open is not moved, and its Card says so. An Issue closed as not planned moves its Task to Done with `wontfix`, where it used to remove it, because the Notes and Labels exist nowhere else. Only your own Delete or Dismiss destroys a Task.

**Only your act in cdeck's pages is yours.** cdeck records who set a Label or wrote a Note. Everything that comes through `cdeck task` counts as an Agent's, even typed by you. Through it an Agent may create Tasks, edit a Local Task's text, set Labels, parents and blockers, add Notes, Claim, finish, and move between Later and Next. It may not move a Task into Now, delete or Dismiss, Dispatch, answer a Gate or Publish. A Trigger fires only on a Label you add in cdeck, so a Label that an Agent or cdeck set, or that was copied, never begins a Run. A triggered Run leaves out Comments written or edited after you added the Label.

Agent steps get no access to `cdeck task`: they return output and cdeck writes it, as ADR-0010 has it.

## Considered Options

- **GitHub stays the source of truth, with write-back** (#92): one place for everything, but two-way changes to the same field need conflict rules, Local Tasks stay second-class, and cdeck can't tell your label from an Agent's, as both use your `gh` login. Its smaller parts were turned down as well: see [`.out-of-scope/github-write-back.md`](../../.out-of-scope/github-write-back.md).
- **Keeping labels in step with GitHub**: lets you label from the GitHub app, but any collaborator, bot or issue template could then fire a Trigger (#270).
- **An MCP server**: typed tools, but it needs configuring for each Agent and takes up context. The skills' tracker instructions are already written as commands.
- **Skills that call the API**: no command to install, but every skill would carry its own copy of the rules.
- **A separate spec document on a Task**: a second kind of thing to list, link and label, where the skills already treat a spec as a ticket.
- **A Card for every Child Task**: nothing hidden, but one spec fills the board.
- **A setting per Project**: a gradual move, but two models would double every rule.

## Consequences

- The record of who did what is no security boundary. cdeck's API has no login, so a Session can call it directly and pass for you, as ADR-0013 already accepts for Agent steps given certain Grants.
- cdeck adds no permission to your Sessions. The setup docs give the rules that let Claude Code and Codex run `cdeck task` unasked. Codex's sandbox has no network by default, so its rule has to run the command outside the sandbox; that is from its documentation and is to be tried before it is documented.
- cdeck's database becomes the only copy of specs and Notes, so it is backed up daily and can be exported as Markdown. Collaborators and cloud Agents can't see what is not Published.
- Finishing a Linked Task in cdeck leaves its Issue open, and the Card says so.
- A Publish creates an Issue that Sync would bring in as a new Task, so it has to be Linked before a Sync can see it as new.
- A Triage label and a Track can disagree. Choosing the `human` Track sets `ready-for-human`, but not the reverse.
- A skill uses cdeck only in a repository whose `docs/agents/issue-tracker.md` points to `cdeck task guide`.
