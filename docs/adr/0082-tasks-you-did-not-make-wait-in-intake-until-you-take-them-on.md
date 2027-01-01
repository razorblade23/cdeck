# Tasks you didn't make wait in Intake until you take them on

Status: accepted, built (T-1110). Amended (T-1227), built: a Take on is answered at once and carried out in the background. Amends [ADR-0001](0001-ideas-are-separate-from-tasks.md): there is a fifth Column. Amends [ADR-0026](0026-a-track-picks-the-workflow-and-one-approval-carries-over.md) and [ADR-0061](0061-triage-assesses-and-a-projects-tracks-route.md): after a Take on, Triage's Approval carries over only to a Track that allows it. Amends [ADR-0036](0036-cdeck-owns-the-work-and-github-is-an-intake.md): where an Issue and an Agent's Task arrive, and what an Agent may do there. Amends [ADR-0070](0070-a-finding-blocks-only-with-a-wrong-outcome-and-every-finding-ends-with-one-disposition.md): where a deferred finding's Task goes.

Later is for Tasks you intend to do, but Sync put every new Issue there, a Run put its deferred findings there, and so did an Agent with its Tasks. You had intended none of them. One Dispatch of Triage on such a Task could also go straight on to writing code.

**Nothing gets onto your Board unless you put it there from cdeck.** Everything else arrives in **Intake**, a fifth Column of each Project: every Issue Sync brings in, yours included, every deferred finding, and every Task an Agent makes. A Child Task made under a Task you have taken on follows its Parent Task instead. Taken on and triaged are separate facts: your own untriaged Tasks never go to Intake.

**Only you take a Task out.**

- **Take on** moves it to the bottom of Later and begins the Project's Triage Workflow, approved by your press for the text you had in view. If that text has changed since, nothing moves.
- **Take on without Triage** only moves it. Take on does the same, and says so, where the Project has no usable Triage Workflow.
- **Turn down** moves it to Done with `wontfix`. Nothing is written to GitHub. Dismiss and Delete still remove a Task for good.

**A Take on is answered at once and carried out in the background.** Reading a Linked Task's Issue from GitHub, and waiting for a busy database, take too long to hold you on one Task. Until it has moved, the Task stays in Intake, marked; the save of the move and its Run ends the mark, and what follows is the Run's. If it is refused, it stays there with the reason on its Card, and changed text is shown when you open it. The press is not saved first, because that save would wait for the same busy database, and losing it in a restart costs only another press.

**A Track says whether it starts once its Task is taken on.** Each Track has a switch, **Start when taken on**, off by default. When the Triage that a Take on began sets the Assessment, the Track's Workflow begins if the switch is on. Otherwise the Task stays in Later, triaged, until you Dispatch it. `▷ Run`, Run Next and Triggers carry their Approval over as before, as there you asked for the work and not only for the Task.

**Nothing runs in Intake.** Runs, Triggers, Sessions and Run children are refused there, so a stranger's Issue costs nothing until you have read it.

**An Agent** may read a Task in Intake, add Notes and Labels, edit a Local Task's text, set parents and blockers, and finish it. It may not move it out or Claim it, and `cdeck task list --ready` leaves it out. A Task you have taken on can't be put under one in Intake, as it would vanish from the Board.

**It is quiet.** The Board doesn't list Intake among its Columns: a wide window has a button with the count that unfolds it, the phone a tab, and neither shows while it is empty. The Desk has one line per Project with something in Intake, in a section of its own at the bottom. It is not under Needs you and sends no Notification, as no work is stopped by it. A Card there says where the Task came from, with the author of an Issue, which cdeck now fetches and keeps. Take on and Turn down are in the opened Task, with its full text in view.

## Cases that follow

- **A Parent Task in Intake** is taken on with its Child Tasks, by one press, and that begins no Triage: it is already broken down.
- **An Issue that is a sub-issue** of a Task you have taken on still waits in Intake, showing its Parent Task, and becomes its Open Child Task when you take it on.
- **A Child Task in Intake under a Parent Task that is not** does not count as its open Child Task until taken on: it holds up no finish, `--ready` or Run, and isn't in the Parent's count.
- **A Task that already has an Assessment** when you take it on skips Triage and goes by its Track and the switch.
- **An Issue reopened on GitHub** goes to Later if you had taken its Task on, or a Task below it, and otherwise to Intake.
- **Tasks in Later when this ships** stay there.

## Considered Options

- **Triage takes a Task out**: no press of yours, but a model reading a stranger's text would decide what is on your Board.
- **Triage runs in Intake**, so that its Assessment helps you decide: it spends tokens on what you would turn down, and anyone who can file an Issue could spend them.
- **A "not taken on" mark on a Task in Later**: no fifth Column, but any code that forgets the mark shows a stranger's Task as yours. Code that lists Next or Later leaves a fifth Column out by itself.
- **Your own Issues skip Intake**: you intended them, but an Agent or script with your `gh` login looks the same.
- **An Agent says whether you asked for the Task**: saves a press, but the rule would rest on the Agent's word.
- **Under Needs you on the Desk**: harder to miss, but one Run can add six at once, and they would bury what is really stopped.
- **Calling it Accept**: the first word for it, but you already Accept what a Failed Run changed.

## Consequences

- A Task you asked an Agent for needs one more press, and the Agent can't Claim it before that.
- A Track with the switch on and a Gate-free Workflow writes code from an Issue after one press. The press is on text you had in view, and the switch is yours alone to set.
- ADR-0001's reason against unsorted Tasks still holds for Ideas: a Task in Intake has a Project, and is already a unit of work.
