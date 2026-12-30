# A change to what a user sees gets a Page check, by an Agent that uses the pages

Status: accepted (T-1127, T-1141), not built. Amends [ADR-0070](0070-a-finding-blocks-only-with-a-wrong-outcome-and-every-finding-ends-with-one-disposition.md): a design review uses its bar too. Amends [ADR-0073](0073-a-run-is-ready-to-merge-when-it-reaches-its-merge-step-and-cdecks-checks-pass-there.md): a Run whose pages couldn't be seen stops at its Gate. It is part of the review ladder (T-920), whose spec will say how it is built.

Our own `design` Workflow has a second Agent look at the running app. The other Workflows change the interface too, and their reviews read only code: of 27 past Tasks that changed interface files through them, 13 say themselves that nobody saw the page in a browser.

In 24 first reviews of a design, eight asked for a fix, with ten findings of P1 or P2, although the builder had looked at its own work. Only one of the ten would show in a plain picture. The others needed someone to use the page: a file lost while a dialog was open, focus lost after Cancel, a refusal shown out of view. So this is a **Page check**, not a review of screenshots.

**Which changes get it.** A Project decides by having the step in its Workflow file or not, so one with no interface leaves it out. For each change the code reviewer, who reads the whole diff, says whether it changes what a user sees or can do on a page, and says yes when unsure. The author doesn't decide. A design Workflow always checks.

**Who does it.** A step of its own, straight after the code review and inside its loop. One fixer gets the findings of both. It is in the shipped `trivial`, `small` and `breakdown`; in `breakdown` it runs on the combined branch, never per Child Task.

**The author looks first**, a Child Task's too, at the pages it changed, at phone and desktop size. It leaves the app built and hands over the commands that show each page and state, as the checker changes no files and can't build.

**How the pages are shown.** The way the repository documents, such as by a preview script. If it documents none, the Agent serves the app against the fakes of its tests. The shipped files hold the browser Grant as a commented example to fill in.

**What it is judged against.** The Goal, the brief or spec, and the interface rules the repository documents, if any. A finding blocks only by the bar of ADR-0070: a control that can't be reached or read, a page that cuts off what the user needs, an unmet point of the brief. Taste never blocks. P0 to P3 no longer decide anything. A finding that doesn't block and whose fix would change what a user sees is only listed: it is no tidy-up, as nobody would look at that fix.

**After a fix.** In every Pass the code reviewer answers again, now about the fix. The Page check runs again if the fix changed a page, or if the last check left something blocking or unseen. It looks at those findings and at the pages the fix touched. So no change to a page is merged unseen, unless you overrule at the Gate.

**Pages that couldn't be seen are never a pass.** The check says `unseen` and why. No fix is spent on it, and the Run stops at the Gate of ADR-0073, saying what to look at. You look yourself, and let the Run go on or stop it. A Project whose pages can never be seen in the Sandbox leaves the step out.

**The model** is Sonnet at high effort, and the check **needs no design skill** (T-1141). Eight old branches were checked again at the commit their design review had seen, twice with each model and with no skill. Every round blocked seven of the ten known faults, and no block was wrong, though one was debatable. Sonnet blocked eight other real faults in each round, for $1.50 a check. Opus blocked nine and then one, for $1.91. The old review, repeated once with its skill and its own prompt, blocked four of the ten and nothing else.

**It takes time.** Sonnet needed 18 minutes on average and 33 at most, so the step gets a limit of 60 minutes.

## Considered Options

- **Choosing by Area**: Areas are set before any code exists, and a Project may have none for its interface.
- **Choosing by file patterns**: they differ in every Project, and miss a change elsewhere that alters a page's text.
- **The code reviewer opens the app itself**: every code review would need the browser Grant, and it would depend on which Agent reviews.
- **A separate call that sees only the pictures, before the diff**, as Kiro Crew does: they give one anecdote for it. The checker is told to use the pages and note what each new control seems to do before it opens the diff, which costs nothing. It isn't blind, as it knows the Task, and we have no evidence that it helps.
- **P2 as a tidy-up**, as ADR-0070 had it: all eight past P2 findings would have blocked by that ADR's own bar, by our reading, and their fixes changed behaviour.
- **The check with a design skill**: the repeated review blocked less. Its prompt differed too, and it ran only once, so this doesn't show that a skill does harm, only that the check does without one.
- **Opus**: about twice as fast, but dearer, and its two rounds differed more.
- **A feature in cdeck that starts a Project's app**: each starts in its own way, and a script in the repository serves people too.

## Consequences

- A check costs about $1.50 and mostly takes 10 to 25 minutes, longer than the design reviews before it ($1.12, mostly 2 to 9 minutes). The author's own look comes on top.
- We found no later visual fault that came from one of the 27 Tasks, so the harm of the gap isn't shown. T-1141 did find 16 real faults in those eight branches that their design reviews had not blocked.
- Whether a page changed is an Agent's word. A wrong no means that nobody looks.
- About three in ten known faults still get through, and the two models miss different ones. The ten are what one review found, not every fault there is. All eight branches are cdeck's own, and the plain prompt was written knowing the ten.
