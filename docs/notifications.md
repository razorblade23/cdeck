# Notifications

cdeck can send a **Notification** to a browser by web push, which arrives even with no cdeck page or installed app open. It sends one when a Session starts [waiting on you](sessions.md#waiting-on-you), about a [Run of a Workflow](workflows/using.md#notifications), when a [Draft arrives](#a-draft-arrives), and a test one when you ask.

## Enabling

Notifications are off until you enable them, in each browser you want them in. There are no keys, accounts or settings to set up.

1. Open cdeck at `localhost` on its own machine, or over HTTPS, such as through [`tailscale serve`](setup.md#over-tailscale-with-https). Browsers allow no web push over plain HTTP to another machine.
2. Press **Notifications: off**, the struck-through bell in the header (in the [phone layout](phone.md#phone-layout), open **Menu**), then **Enable notifications**, and allow them when the browser asks.
3. Press **Send test notification**. It shows even though you are looking at cdeck.

**Disable notifications**, in the same place, turns them off for that browser. If enabling is unavailable or fails, the same place says why.

"Each browser" means each browser profile and address: `localhost` and the Tailscale address count as two, and so do two browsers on one device. Each gets its own Notifications, and looking at cdeck in one neither quiets nor clears the other.

## What notifies

Each enabled browser gets a Notification when a Session of any Project becomes **Needs input** or **Ready** and stays so for 10 seconds. Every Notification about a Task reads alike: the title is **T-42 · Fix login redirect** (the Task's title cut to 80 characters), and the body is one short sentence, such as "Needs your input.", that says what happened and whether you are needed, with the Project's name on a second line. The sentence is at most 200 characters on one line, cut at a word and ended with `…` if longer. cdeck words both; the browser shows them as they are. The message holds the state, the Task's id and title, the Project's name and those two texts, with a very long title or name shortened, and nothing else of the work: no question and no reply.

- Each wait is told of once. A move between Needs input and Ready notifies again; a further prompt while the Session still reads Needs input doesn't, and neither does going back to **Working**.
- A Session that ends, or moves on, within the 10 seconds sends nothing.
- Once a Session that has been told of goes back to **Working**, reports nothing waiting, or ends, a *settled* message closes its Notification in every enabled browser and shows nothing. A move between Needs input and Ready doesn't settle: the new Notification replaces the old one. Nothing settles for a Session already waiting when cdeck started, or while tmux can't be queried. What was told of is kept in memory only.
- A browser stays quiet about Sessions while a cdeck window in it is visible and focused. A window that is visible but not focused, such as one on a second monitor while you type elsewhere, does not quiet it, and neither does looking at the Session with `tmux attach`. What a browser kept quiet about is not shown after you switch away. Your other browsers are notified all the same, and the test Notification always shows.
- Sessions already waiting when cdeck starts send nothing, nor do changes made while it was down. After tmux has been unqueryable for a while, nothing is sent a second time.
- A push service keeps a message for an hour for a browser it can't reach, then drops it. A newer message about a Task replaces one still undelivered. While one is still being sent to a browser, only the newest of those that follow it about that Task is sent after it.
- A send that fails is logged and not retried.
- A Notification follows the [Session state](sessions.md#session-state), so it can be missing or out of date where that misleads, and a Session that reports nothing sends none.

`CDECK_NOTIFICATION_DELAY_SECONDS` changes the 10 seconds, to anything above 0 and up to 3600.

A [Run](workflows/using.md#notifications) notifies at once when it reaches a Gate, each time it starts [Asking](workflows/using.md#asking), when it fails or is Cancelled by something other than you (a waiting Run Cancelled because a blocker was dropped as `wontfix` included), when a Notify step runs, and once per Attempt when an Agent step comes [near its Time limit](workflows/using.md#extending-a-running-steps-time) (again only after an extension took it out of that range). A step that [falls back](workflows/using.md#stopped-by-plan-limit) to a second Agent at a Plan limit sends nothing then: you hear of it only if the Run fails. Such a Notification is worded like those about Sessions: the title is the Task's id and title, and the first line of the body is one short sentence that says whether you are needed ("Waiting at a Gate for your Answer.", "The Run failed: …", "The Run was cancelled. Nothing needs you.", "8 min of 60 min left on implement. Add time to keep it running."), which for a Notify step is its message, kept to one line of 200 characters. A [list of findings](workflows/spec.md#findings-adr-0070-adr-0075) named in a message reads as text there, so it is cut like any other. The Project's name is on the second line. One for Asking holds no questions: those are shown in cdeck. A Gate with exactly two answers that is the Workflow's own, that no Delegate step names in `approved_by`, none of whose answers [overrules findings](workflows/spec.md#overruling-findings-at-a-gate-adr-0075), and that is not the Gate after an Agent resolved Conflicts or for a Track change, is eligible ([ADR-0051](adr/0051-some-gates-can-be-answered-from-their-notification.md)). Its Notification shows the Gate's message, its references filled in as the Gate sheet shows it, on one line cut at 200 characters ("Waiting at a Gate for your Answer." if the message is empty or can't be filled in), and its two answers as buttons. Any other Gate still says "Waiting at a Gate for your Answer." and has no buttons; it, and every Asking, is answered only in cdeck. The Gate of a [suggestion of Triage's](board.md#suggestions-of-triage) is one of these, but says the same words as its Card, such as "Duplicate of T-12?" or "Already done?". What is said above about Sessions, the delay and staying quiet included, does not apply to it.

A Run that Completed but is not ready to merge is listed under [Needs you](desk.md#ready-to-merge) and sends no Notification.

## A Draft arrives

Submitting a [Draft](../GLOSSARY.md) of a Workflow file notifies at once, including a Draft that replaces an earlier one of the same file. The title is **Draft: ** and the file's id. The first line of the body says whether it is a new file or a change, and the reason, at most 200 characters; the second is the Task whose Session wrote it and that Task's Project, left out for a Draft you submitted yourself. A submit that is refused sends nothing. A newer Notification about the same file replaces an older one. It is never settled and holds no text of the Draft. What is said above about Sessions, the delay and staying quiet does not apply to it.

Submitting a [Draft of a Project's Kinds, Areas and Tracks](workflows/tracks.md#drafts-of-the-lists) does the same. The title is **Draft: ** and the Project's name, the first line of the body the reason, and the second the Task whose Session wrote it. A newer Draft of that Project replaces the Notification. Tapping it takes an open cdeck window to that Project's Edit project with the Draft opened, or opens a window there; where the Draft is stale you are asked first, as with **Open draft**.

## Answering from a Notification

Pressing one of the two buttons answers the Gate without opening cdeck. The Notification first asks cdeck whether the Task's text has changed since the Run started. If it has, or cdeck can't tell, nothing is answered: it takes you to the Run page as a tap would, or, if the browser no longer allows a window to open, is replaced by "The Task changed since the Run started. Open the Gate in cdeck." Otherwise the answer is sent as yours, with no Note, and only if the Run still waits at that very Gate, so a Notification left over from before a Retry, or from an earlier Gate, answers nothing. The Notification is then replaced:

- **Answered** and the answer's name (such as "Answered go."), then the Task's title, when the answer was taken.
- **Already answered in cdeck.** when the Run no longer waits at that Gate. Nothing changes.
- **Couldn't answer: …** and the reason, for any other failure, such as a lost connection.

Tapping the replacement takes you to the Run page. A tap on the Notification itself, not a button, does what it always did. Browsers that show no buttons, such as Firefox on the desktop, show the Notification without them. Browsers show at most two.

A *settled* message, which holds no Task title, Project name or text, closes a Run's Notification in every enabled browser, once what it asked of you has been done, and shows nothing: a Gate is answered, Asking is answered or carried on, a failed Run is retried, a Run is Cancelled by you (whatever it last showed, or while At a Gate or Asking), and, after a near-limit Notification, an extension takes the step out of that range or its Attempt ends. A Notify step's message and a Cancel by something other than you are never settled; the Run's next Notification replaces them. If the same step also sends a newer Notification about the Run, such as the next Gate, only that is sent.

## Replacing, tapping and clearing

- A browser shows at most one Notification about each Task's Session, and one about each Run. A newer one replaces it and gets your attention again.
- Tapping one about a Session brings an open cdeck window forward and takes it to that Task's [Terminal](terminal.md#terminal) page without reloading, or opens a window there if none is open. Of several, it picks the focused one, else a visible one. A window that leaves another page for it loses what was typed there and not saved. If the Session has ended meanwhile, you see what that page shows without one.
- Tapping one about a Run takes an open cdeck window to that Run's [page](workflows/using.md#the-run-page), `/runs/<id>`, without reloading, or opens a window there if none is open, picking among several as above. In a window wide enough for [two or three panes](desk.md#panes) that address shows the Desk with that Run in the middle pane. One about a step near its Time limit scrolls to the step's **+15 min** and **+30 min** and focuses them.
- Tapping a test Notification brings an open cdeck window forward as it is, or opens the board.
- Loading cdeck in a focused window, or coming back to one, clears all of that browser's Notifications. A window that is only visible clears nothing.
- A Notification whose Gate, questions or wait has been dealt with is [settled](#what-notifies): it disappears in every enabled browser, the one you answered in included, and a browser that was offline never shows it, as the settled message replaces one the push service still holds. A Notification that was not settled, such as a Notify step's message, stays until you open or come back to cdeck in that browser, or dismiss it.

## Supported browsers

| Browser | Support |
| --- | --- |
| Firefox and Brave on the desktop, Chrome and Brave on Android | Supported |
| Firefox on Android, and every other browser | Best effort |

- **Brave on the desktop** needs **Use Google services for push messaging** switched on in `brave://settings/privacy`. Without it, enabling fails.
- A **desktop browser that is fully closed** should be expected to receive nothing.
- **Brave on Android** relies on Google Play Services, and delivery with it closed is unconfirmed. Android may delay messages to save battery, and a force-stopped browser probably receives nothing.
- Private windows may not support web push.
- A *settled* message shows nothing, which browsers limit. **Chrome** and **Brave** may show their own "site updated in the background" notice once the site's allowance of silent pushes runs out, **Firefox** counts them against a quota, and **Safari** and **iOS** may drop the subscription.
- **Safari** and **iOS web apps**, best effort like the rest, require every push to show something, as far as is known (untested). [Staying quiet](#what-notifies) while cdeck is focused may then lead them to drop the subscription or the permission. If Notifications stop there, enable them again.

## What turns them off

Besides **Disable notifications**: blocking notifications for the site in the browser's settings or resetting that permission, or clearing the site's data. Allowing them again does not turn them back on: enable them again in cdeck. A push service that says a browser's subscription is gone has cdeck forget it, at the next send. An enabled browser registers itself again each time cdeck loads in it, so a changed subscription is picked up then.

For every browser at once, `CDECK_SESSION_WATCH_ENABLED=false` turns off the Notifications about Sessions, as it stops the [checks of tmux](board.md#live-updates) they come from. The test one still works.

## What leaves your machine

An eligible Gate's message, up to 200 characters, and its two answer names leave your machine in the same way, as does a Notify step's message. Messages go through the push service of the browser's vendor, so cdeck needs outbound internet access to send them. They are encrypted for your browser: the service sees when a message goes and to which browser, not what it says. cdeck gives push services the placeholder contact `mailto:notifications@example.com`, nothing about you. It keeps its own signing key pair and the subscriptions in its database.
