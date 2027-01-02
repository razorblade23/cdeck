# Changelog

What changed in cdeck, newest first. Each merged Pull request adds its title under **Unreleased** by itself, through [`.github/workflows/changelog.yml`](.github/workflows/changelog.yml); a Pull request labelled `skip-changelog` is left out. A [release](docs/testing.md#releases) renames **Unreleased** to its version and date, starts a new, empty **Unreleased** above it, and is tagged `v<version>`.

## Unreleased

- Make Board cards more compact and intuitive ([#755](https://github.com/razorblade23/cdeck/pull/755))
- Make auto merge functionality depend on a check in Track ([#754](https://github.com/razorblade23/cdeck/pull/754))
- Hide Workflow Start and Selection buttons when the track is `human` or `session` ([#753](https://github.com/razorblade23/cdeck/pull/753))
- Make Settings and Edit Project selections unified ([#752](https://github.com/razorblade23/cdeck/pull/752))
- Merging from cdeck does not wait for CI to complete ([#751](https://github.com/razorblade23/cdeck/pull/751))
- Priorities: choose which Runs go first in the Queue ([#750](https://github.com/razorblade23/cdeck/pull/750))
- Polish "Live Sessions" drawer (opened with Sessions button in header) ([#749](https://github.com/razorblade23/cdeck/pull/749))
- Public docs need an update ([#748](https://github.com/razorblade23/cdeck/pull/748))
- A Follow-on Run may be given the same Note twice after a Retry or an Accept ([#747](https://github.com/razorblade23/cdeck/pull/747))
- Browser tests that catch breakage in cdeck's pages and daily flows ([#746](https://github.com/razorblade23/cdeck/pull/746))
- A Tab stop on an ended Terminal shows no focus ([#745](https://github.com/razorblade23/cdeck/pull/745))
- Completed tasks do not show up on the board, but are completed as runs in desk. ([#744](https://github.com/razorblade23/cdeck/pull/744))

## 0.2.4 - 2027-01-02

- Saving a Task or a Note takes a tenth of a second instead of 3 to 5 ([#743](https://github.com/razorblade23/cdeck/pull/743))
- Intake "Take On" button is slow ([#742](https://github.com/razorblade23/cdeck/pull/742))
- Let an Agent step make the public docs' pictures, and humanize the public docs ([#741](https://github.com/razorblade23/cdeck/pull/741))
- Closing a drawer left open while the Task was merged elsewhere drops the focus to the body ([#740](https://github.com/razorblade23/cdeck/pull/740))
- The Merge button on the phone Run page is about 27 px tall ([#739](https://github.com/razorblade23/cdeck/pull/739))
- Agent steps renew their own login, and a failed login says so ([#738](https://github.com/razorblade23/cdeck/pull/738))

## 0.2.3 - 2027-01-01

- Merge drawer is slow and blocks when checking Github ([#737](https://github.com/razorblade23/cdeck/pull/737))
- Keyboard focus drops to the body when the Session list is briefly unreadable ([#736](https://github.com/razorblade23/cdeck/pull/736))
- A step no longer fails because of a git pull or other Agents' branches ([#735](https://github.com/razorblade23/cdeck/pull/735))
- Notes have Categories and can be marked Superseded, so Agents get only the ones they need ([#734](https://github.com/razorblade23/cdeck/pull/734))
- Tab does not leave the Terminal input after its Session has ended ([#733](https://github.com/razorblade23/cdeck/pull/733))
- A refused press still stays if this page never saw the other Continue fresh under way ([#732](https://github.com/razorblade23/cdeck/pull/732))
- A refused press stays after Continue fresh was started elsewhere and has ended ([#730](https://github.com/razorblade23/cdeck/pull/730))
- Pressing Cancel by keyboard drops focus to the page body ([#729](https://github.com/razorblade23/cdeck/pull/729))
- Focus ring on a dimmed button is faint ([#728](https://github.com/razorblade23/cdeck/pull/728))
- A refused press of Continue fresh stays after the state has moved on ([#727](https://github.com/razorblade23/cdeck/pull/727))
- Cancel on one Task can show another Task's refused press under it ([#726](https://github.com/razorblade23/cdeck/pull/726))
- In the Task panel, keyboard focus drops to the page body when Cancel goes ([#725](https://github.com/razorblade23/cdeck/pull/725))
- A version manager's shim works as the node that runs the Sandbox ([#724](https://github.com/razorblade23/cdeck/pull/724))
- A step that runs out of memory fails alone, and says so ([#723](https://github.com/razorblade23/cdeck/pull/723))
- Intake: a place for Tasks you haven't taken on yet ([#722](https://github.com/razorblade23/cdeck/pull/722))

## 0.2.2 - 2026-12-31

- Turn down a narrower rule for the Page check ([#721](https://github.com/razorblade23/cdeck/pull/721))
- Keyboard focus drops to the page body after pressing Continue fresh ([#720](https://github.com/razorblade23/cdeck/pull/720))
- A refused Cancel or Send stays under the bar after the state has moved on ([#719](https://github.com/razorblade23/cdeck/pull/719))
- Add Grants section to public docs ([#718](https://github.com/razorblade23/cdeck/pull/718))
- Make header more compact when Start Fresh is activated and polish it ([#717](https://github.com/razorblade23/cdeck/pull/717))
- The guide and shipped Workflows no longer mislead an update, and a hung command can't use up the Page check (T-1181, T-1188) ([#709](https://github.com/razorblade23/cdeck/pull/709))
- Add Ctx (context) mark in Task details, next to Continue Fresh button ([#716](https://github.com/razorblade23/cdeck/pull/716))
- Accept on an older Failed Run leaves the Card showing the later Run's line ([#715](https://github.com/razorblade23/cdeck/pull/715))
- When Task is running in Track run, hide Session run button and a selector for agent. ([#714](https://github.com/razorblade23/cdeck/pull/714))
- Saving workflows when extending grants force you to scroll to the botom to confirm. ([#713](https://github.com/razorblade23/cdeck/pull/713))
- A list made inside a Repeat can become Tasks without a Gate ([#712](https://github.com/razorblade23/cdeck/pull/712))
- Closing quick capture while it saves loses the Idea if the save fails ([#711](https://github.com/razorblade23/cdeck/pull/711))
- Editing a Note can overwrite the path of a file that arrives meanwhile ([#710](https://github.com/razorblade23/cdeck/pull/710))
- Dispatch can't be reached on desktop when the Run window is taller than the screen ([#708](https://github.com/razorblade23/cdeck/pull/708))
- A review that ends, and Runs that say whether they are ready to merge ([#706](https://github.com/razorblade23/cdeck/pull/706))
- ADR-0079: an Agent updates your Workflow copies by a guide, and old files keep working ([#705](https://github.com/razorblade23/cdeck/pull/705))
- ADR-0078: a step can keep its own model, whatever is chosen at Dispatch ([#704](https://github.com/razorblade23/cdeck/pull/704))
- ADR-0077: a Project's review rules are in its own documents ([#703](https://github.com/razorblade23/cdeck/pull/703))
- ADR-0076: what you say during a Run reaches every later step that judges or fixes ([#702](https://github.com/razorblade23/cdeck/pull/702))
- ADR-0075: where review findings live and how they reach the Gate, Tasks and the Merge dialog ([#701](https://github.com/razorblade23/cdeck/pull/701))

## 0.2.1 - 2026-12-30

- Keep long code, the header and the edit form within their room ([#698](https://github.com/razorblade23/cdeck/pull/698))
- Keep the keyboard focus on Move, and on the Task number pressed in the Blocked view ([#700](https://github.com/razorblade23/cdeck/pull/700))
- Keep text you typed or sent from being lost, repeated or overwritten ([#699](https://github.com/razorblade23/cdeck/pull/699))
- Keep the Desk's and a Run's shortcuts still while something is open over the page ([#696](https://github.com/razorblade23/cdeck/pull/696))
- Keep the focused link and an opened details in view in a shortened text ([#697](https://github.com/razorblade23/cdeck/pull/697))
- Decide the Page check's model, and that it needs no design skill ([#695](https://github.com/razorblade23/cdeck/pull/695))
- Decide which changes get a Page check ([#694](https://github.com/razorblade23/cdeck/pull/694))
- Decide when a Run is ready to merge ([#693](https://github.com/razorblade23/cdeck/pull/693))
- Replace "Continue fresh" button in header bar with an icon ([#692](https://github.com/razorblade23/cdeck/pull/692))

## 0.2.0 - 2026-12-28

- Make releases with a version tag from the changelog workflow ([#691](https://github.com/razorblade23/cdeck/pull/691))
- Bug in workflows ([#690](https://github.com/razorblade23/cdeck/pull/690))
- Continuation Note improvements ([#689](https://github.com/razorblade23/cdeck/pull/689))
- Continue a Session in a fresh conversation from a handoff ([#688](https://github.com/razorblade23/cdeck/pull/688))
- Decide what a change's Goal is and who may change it ([#687](https://github.com/razorblade23/cdeck/pull/687))
- Decide what blocks a merge and how each review finding ends ([#686](https://github.com/razorblade23/cdeck/pull/686))
- Add "File" button to Note on Tasks? ([#685](https://github.com/razorblade23/cdeck/pull/685))
- Name a Worktree's branch T-<number>/<title>, without cdeck/ ([#684](https://github.com/razorblade23/cdeck/pull/684))
- Wrap wide tables in the Terminal instead of cutting them off ([#683](https://github.com/razorblade23/cdeck/pull/683))
- More public docs pages, and the app problems found while writing them ([#682](https://github.com/razorblade23/cdeck/pull/682))
- Say what an answer the Gate's Guard stops really does ([#681](https://github.com/razorblade23/cdeck/pull/681))
- Public docs: a site for people who use cdeck ([#680](https://github.com/razorblade23/cdeck/pull/680))
- turn down write-back of a Task's state to its Issue ([#679](https://github.com/razorblade23/cdeck/pull/679))
- turn down a proxy that keeps the Agent's login out of the Sandbox ([#678](https://github.com/razorblade23/cdeck/pull/678))
- turn down a copy of a service container for each Run ([#677](https://github.com/razorblade23/cdeck/pull/677))
- turn down Workflows made of several files ([#676](https://github.com/razorblade23/cdeck/pull/676))
- Document starting an MCP server without an install, and turn down a kept cache ([#675](https://github.com/razorblade23/cdeck/pull/675))
- turn down containers as a Sandbox backend ([#674](https://github.com/razorblade23/cdeck/pull/674))
- Add merged Pull requests to the changelog again ([#673](https://github.com/razorblade23/cdeck/pull/673))
- Track engineering review follow-ups for test coverage and module boundaries ([#672](https://github.com/razorblade23/cdeck/pull/672))
- Discarding a Workflow Draft can delete a newer Draft for the same file ([#671](https://github.com/razorblade23/cdeck/pull/671))
- Return a JSON 404 for unknown API paths when serving the built frontend ([#670](https://github.com/razorblade23/cdeck/pull/670))
- First run asks about unsaved changes between Desk and Board, though nothing would be lost ([#669](https://github.com/razorblade23/cdeck/pull/669))
- Let an Agent resolve a Conflict with the default branch, and tell Agents of Parallel work ([#668](https://github.com/razorblade23/cdeck/pull/668))
- Run all backend tests on Pull requests, and add a diagnoser subagent ([#663](https://github.com/razorblade23/cdeck/pull/663))
- Sandbox issue ([#662](https://github.com/razorblade23/cdeck/pull/662))
- Edit project is replaced by another Project's form when its Project is archived elsewhere ([#661](https://github.com/razorblade23/cdeck/pull/661))
- Reconnecting dialog issue ([#660](https://github.com/razorblade23/cdeck/pull/660))
- Write the Pull request's description from everything the Runs did ([#659](https://github.com/razorblade23/cdeck/pull/659))
- Each Project counts its own Task numbers ([#658](https://github.com/razorblade23/cdeck/pull/658))
- Polish Run drawer ([#657](https://github.com/razorblade23/cdeck/pull/657))
- Add "x minutes ago" to Needs You column in Desk view ([#656](https://github.com/razorblade23/cdeck/pull/656))
- ask before Edit project and New project drop unsaved changes ([#655](https://github.com/razorblade23/cdeck/pull/655))
- Agents can draft a Project's Kinds, Areas and Tracks ([#654](https://github.com/razorblade23/cdeck/pull/654))
- Kinds belong to each Project, not to all of them ([#653](https://github.com/razorblade23/cdeck/pull/653))
- The editor offers an MCP server Grants that the file check always refuses ([#652](https://github.com/razorblade23/cdeck/pull/652))
- Flaky test: dismissing a Linked Task cancels and removes its Run ([#651](https://github.com/razorblade23/cdeck/pull/651))
- Backend tests can write to the real ~/.config/cdeck ([#650](https://github.com/razorblade23/cdeck/pull/650))
- breakdown-grill still escalates with a track field, not effort or kind ([#649](https://github.com/razorblade23/cdeck/pull/649))
- Four real-Sandbox tests are skipped in a full suite run, though they pass with a short temporary path ([#648](https://github.com/razorblade23/cdeck/pull/648))
- make the triage-local prompt fit any Project ([#647](https://github.com/razorblade23/cdeck/pull/647))
- let npm, cargo and other tools use a step's private cache ([#646](https://github.com/razorblade23/cdeck/pull/646))
- Starting points no longer carry cdeck's own Verify commands ([#645](https://github.com/razorblade23/cdeck/pull/645))
- In VortexTeamMonorepo - Workflow problems ([#644](https://github.com/razorblade23/cdeck/pull/644))
- Polish Workflows view ([#643](https://github.com/razorblade23/cdeck/pull/643))
- per-Project Workflows: copy to a Project, group by Project, warn of missing Verify directories ([#642](https://github.com/razorblade23/cdeck/pull/642))
- A full test suite that was not run looks like a finished Run ([#641](https://github.com/razorblade23/cdeck/pull/641))
- Make the Now WIP limit configurable (default 2) ([#640](https://github.com/razorblade23/cdeck/pull/640))
- let Claude Code steps write their private cache ([#639](https://github.com/razorblade23/cdeck/pull/639))
- give each step a private, writable cache ([#638](https://github.com/razorblade23/cdeck/pull/638))
- prettify README.md ([#637](https://github.com/razorblade23/cdeck/pull/637))
- stepFields.test.ts fails on the Repeat step of breakdown.yaml ([#636](https://github.com/razorblade23/cdeck/pull/636))
- Prepare cdeck for open sourcing ([#635](https://github.com/razorblade23/cdeck/pull/635))

## 0.1.0 - 2026-12-21

The first public release. What cdeck could do by then:

- A board per Project (Now, Next, Later, Done) with a limit on Now, a Blocked view, Ideas, and Tasks synced from GitHub Issues with their Comments.
- The Desk: every Session and Run that is waiting for you, across all Projects.
- A Claude Code or Codex Session behind each Task, in tmux, with the terminal in the browser, image and file uploads, a chosen model, Handoff notes and Notifications.
- Parallel Sessions, each Task in its own git Worktree, with draft Pull requests and merging from cdeck.
- Workflows: YAML pipelines of Agent, Model, Gate, Task, Issue, Combine and Merge steps, version 2 files with Guards and Repeat steps, edited in the browser as a Step tree.
- Every program of a Run in one Sandbox (`srt` with bubblewrap), with Grants for domains, read paths, Unix sockets and MCP servers.
- Triage that assesses a Task's Kind, Effort and Areas, and Tracks that route it to a Workflow; Run Next, Run children and breaking down big Tasks into Child Runs that are combined into one branch.
- Model steps on a local Backend such as Ollama, with a fall-back to Claude, and Activity lines.
- `cdeck task`, `cdeck run` and `cdeck workflow`: cdeck as the issue tracker of a repository's Agents.
- A phone layout, installable to the home screen, and daily database backups.
