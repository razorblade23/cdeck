# Sessions

**Start** on a Card runs `claude` in the Project's working directory, or in the Task's [Worktree](worktrees.md#parallel-sessions), in a tmux session named `task-<task id>` on your default tmux server. Join it with the command shown in the Task panel and the [Sessions](#sessions) list, such as `tmux attach -t '=task-1'`. The tmux session closes when Claude Code exits, along with any panes or windows you added to it. You may [move Claude's pane](#moving-claudes-pane) elsewhere. A Start of a Linked Task first reads its Issue's [Comments](#comments-in-the-starting-prompt), for which it waits at most 10 seconds; nothing is held for the Task yet, so a refusal, such as for a full Now, can also take that long to appear. Start and Resume are refused for a Task in [Intake](board.md#intake), before anything is read. If you move the Task to another Column during that read, it stays where you put it, with its Session, and nothing is swapped; a move to Done refuses the Start. **Stop it and continue** doesn't stop a Session that appeared meanwhile on a Task you didn't confirm: the Start is refused and you are asked again. The launch then takes a few seconds: if Claude Code exits in that time, the Start fails, the board stays as it was and what Claude Code printed is shown. During those seconds the Task's slot in Now, and the Swap you chose, are held for it: a change that would take the slot is refused, so try it again once the Start is over. If you move the Task itself meanwhile, it stays where you put it, with its Session.

Once a Task has had a Session, its Card offers **Resume** instead, with **Start fresh** in its [**⋯** menu](board.md#more-ways-to-start). While the Task has an unfinished Run, its Card offers [none of the three](board.md#card-controls). Resume runs `claude --resume` where a Start would run, in the Project's current working directory or the Task's [Worktree](worktrees.md#parallel-sessions), which continues the Task's last conversation without sending the starting prompt again; a long conversation may open with a Claude Code dialog, which you answer in its Terminal or by attaching. Start fresh begins a new conversation, which replaces the old one once the launch succeeds, or as soon as cdeck sees that a prompt has been sent in it: it then stays, even if the launch fails, as it is the one last prompted in. Resume follows the same rules as Start and likewise fails if Claude Code exits within a few seconds. Claude Code deletes transcripts after 30 days by default; set `cleanupPeriodDays` in your Claude Code settings to change that. A Resume of a deleted conversation fails and offers Start fresh.

The Task's last conversation is the one in which a prompt was last sent, even if you switched inside the Session, such as with `/clear` or `/resume`. A conversation you switched to and sent nothing in doesn't count: after `/clear` and an exit, Resume continues the one before. A prompt need not be one you typed, as Claude Code also sends one when a background subagent or shell finishes. cdeck learns of the conversation from its [hooks](#session-state), looking about once a second while it runs, and again as you **Stop** a Session, also by moving its Task to Done or with **Stop it and continue**. So Resume continues an earlier conversation in these cases:

- You switched and sent a prompt, and the Session ended by itself, not by a Stop from the board, within about a second or while cdeck was down. With `CDECK_SESSION_WATCH_ENABLED=false` only a Stop from the board notices a switch.
- You switched, sent a prompt and switched again within about a second, before cdeck looked, and sent nothing after that: the conversation you sent the prompt in is never stored, not even by a Stop.
- You stopped the Session from the board just as tmux briefly failed to answer: the Stop goes ahead without storing a conversation you had switched to and sent a prompt in that cdeck hadn't seen yet.
- The Session reports nothing, as when it was launched by an earlier version of cdeck or hooks are turned off (such as by `disableAllHooks`): Resume then continues the conversation cdeck launched it with.

**Sessions** in the header, with no count (in a wider window an icon of stacked layers), opens a list of every live Session of all Projects, with their number beside its heading. Each is one row: the Task's title, cut after two lines, then its [Session state](#session-state) and how long that has lasted, its Project and how long ago the Session started. Pressing the row opens its [Terminal](terminal.md#terminal). Two icons stand beside it:

- **Copy attach command** copies the command that joins the Session, which its tooltip shows, and turns into a tick for two seconds. Should copying fail, the command shows in the row, selected, to copy by hand. The command works in any shell on this machine, including one reached over SSH or mosh, as the same user. A Session that [can't be attached to](terminal.md#moved-sessions) has no such icon, and its row says why.
- **Stop**, after you confirm, ends the Session and leaves its Task where it is. A refusal shows in the row. If the row had the keyboard focus, that goes to the next row, else the one before, else **Close**.

The list closes on **Close** (the cross), **Sessions**, Escape, Android's back, a press anywhere else, or when you open a Terminal from it. The focus then goes back to **Sessions**, or on the Terminal page and in the Focus view to the Terminal; after a press elsewhere it stays where that press puts it. Escape typed in a Terminal still goes to the Agent and leaves the list open.

A Task has at most one Session at a time, and so does a Project unless it has [Parallel Sessions](worktrees.md#parallel-sessions) on. With the switch off, a Start or Resume in a busy Project is refused, naming every Task that holds a Session, and offers **Stop it and continue** (**Stop them and continue** if there are several), which after your confirmation stops the Sessions of the Tasks named and opens the new one. If another Task of the Project has got a Session since you were asked, for example from another device, nothing is stopped or opened, and you are asked again about those that hold one then. Your confirmation is for the Tasks, so it also covers a newer Session of a Task named, and one that has ended meanwhile is no obstacle. If the new Session then fails to launch, those stopped stay stopped. Should moving or adding a Task into a full Now on the board ask for a Swap while you are being asked this, the Swap question takes its place, and if it asks while the Start or Resume is still under way, you are not asked this at all: either way, no Session is stopped or opened for that Start or Resume.

- Claude Code starts with your own settings. cdeck adds only its [Session state](#session-state) hooks and its [status line command](#context-use-and-plan-limits), which runs yours, and no permission flags; put any extra `claude` arguments in `CDECK_CLAUDE_ARGS`, for example `CDECK_CLAUDE_ARGS=--permission-mode plan`. The starting prompt of a Linked Task contains the Issue's text and some of its Comments, which on a public repo someone else may have written, so choose the permission mode with that in mind.
- `tmux` and `claude` must be on the `PATH` of the cdeck process; `codex` too, to run [Codex](#codex).

## Codex

Besides Claude Code, a Session can run [Codex](https://github.com/openai/codex) (`codex`). It is offered once `codex` is on the `PATH` of the cdeck process and logged in, which cdeck checks with `codex login status`, a call that spends nothing. The answer is kept for under a minute, so installing Codex, logging in or out is noticed without a restart. Claude Code is offered once `claude` is on the `PATH`; whether it is logged in is not checked.

Where **Start** or **Start fresh** is offered and more than one Agent is installed, an **Agent** list sits with it, with the default Agent chosen. A Start with no Agent chosen runs the default one. The server refuses an Agent it doesn't know, or one that isn't installed, and starts nothing. A **Resume** has no list: it runs the Agent of the Task's last conversation, which the Task keeps with the conversation. A Task that had its last conversation before Codex was supported has Claude Code. Beside **Resume**, the Task says which Agent that is, such as "Codex conversation". If that Agent is no longer installed (or Codex is not logged in), Resume is refused with a message naming it, and nothing changes: the Task keeps its conversation, and **Start fresh** runs the default Agent.

A Codex Session opens in a [Terminal](terminal.md#terminal) like any other and **Stop** ends it. cdeck launches `codex --no-daemon`, with the Session's directory marked trusted, the update check off and cdeck's [hooks](#codex-sessions) given for that launch only, so that no trust, update or hook-review dialog stops the Session; nothing is written to your Codex configuration. The starting prompt is passed as the last argument, so it is limited to the same 131,071 bytes as for Claude Code and may not hold a NUL character. Put any extra `codex` arguments in `CDECK_CODEX_ARGS`. In the Terminal's prompt a newline is typed with `Ctrl+J`. A Starter skill is invoked as `$<skill>`.

A Codex Session reports its [Session state](#session-state), its conversation, so a Codex Task can be **Resumed** (`codex resume`), a [Handoff note](handoff-notes.md) when it ends, and its [context use and plan limits](#context-use-and-plan-limits). Codex's models are [asked of Codex](#how-codex-models-are-listed), and each Agent has its own [Default model](#default-model). Starter skills are kept [per Agent](#starter-skills).

## New session

**New session**, at the top of **Now** on a Project's board, in the wide and the phone layout, opens Claude Code or Codex as if you had typed `claude` or `codex` in a terminal: no prompt is sent, and you type the first message in the [Terminal](terminal.md#terminal), which one click shows. A chevron beside it shows the same **Agent** and model pickers as **Start** (the Default Agent and its [Default model](#default-model) unless you change them). No [Starter skill](#starter-skills-at-start) is asked about, as a skill is itself a prompt.

It makes a Local Task in **Now** with an empty body, titled after the Agent, such as "Claude Code session" or "Codex session", and opens its Session in one request. You can rename, link, move and delete the Task like any other. It stays in **Now** when its Session ends: nothing removes it or moves it to Done.

The Session is launched as for a Start, with the same hooks, status line, extra arguments, model and directory, and in a [Worktree](worktrees.md#parallel-sessions) of the new Task, named after its title, when Parallel Sessions is on, but the Agent is given no prompt at all. The usual rules apply: the new Task counts towards the WIP limit, so a full Now asks for a Swap, and a busy Project without Parallel Sessions asks **Stop it and continue**; your answer keeps the Agent and model you chose. If the request is refused, you cancel a question, or the Agent fails to launch, no Task is left, no Worktree and no change to Now, and the failure's message and what the Agent printed are shown. Sessions you confirmed stopping stay stopped, as for a Start. Should a Session that could not be stopped possibly still run, its Task is kept, as its Worktree is.

There is nothing to **Resume** until a prompt has been sent: `claude --resume` refuses a conversation in which none was, so the Task keeps no conversation after an unprompted launch, though it keeps the Agent and model it was launched with. If the Session ends first, the Card offers **Start**, which is an ordinary Start: it sends the starting prompt built from the Task's title and body as they then are. Once you have sent a prompt, cdeck stores the conversation as it does for any Session, and after the Session ends the Card offers **Resume**, which continues it with that Agent and model.

Claude Code reports **Ready** as its conversation begins. Codex reports nothing until the first prompt, so its Session shows **Running** until then (see [Codex Sessions](#codex-sessions)); cdeck doesn't guess a state.

## Moving Claude's pane

The Session is Claude's pane, in whichever tmux session of the same server it is. After you move it, as with `tmux join-pane`, it goes on as the Task's live Session: it reports its [Session state](#session-state), [context use](#context-use-and-plan-limits), conversation and [exchange](handoff-notes.md#where-a-note-comes-from), keeps its start time, and no second Session can be started for the Task. A pane moved to another tmux server is not followed.

- The [Terminal and the attach command](terminal.md#moved-sessions) go to where the pane is.
- **Stop** on a moved Session ends only Claude's pane, leaving the tmux session you moved it into alone. It also closes what is left of `task-<task id>`, with any panes you added there, as happens when Claude Code exits by itself.
- Ending one Session never ends another Task's. If `task-<task id>` holds another Task's Claude, only the ending one's pane closes, and the tmux session stays.
- cdeck knows the tmux sessions it made from yours, not by their names. A tmux session of yours that happens to be named `task-<task id>` is never closed or renamed, and while one is there, that Task's Start and Resume fail with `duplicate session`.

If Claude's pane is closed in a way tmux doesn't tell cdeck of, such as by `tmux kill-pane` from a shell outside its tmux session, or by `tmux kill-window` on its window while a tmux session of yours is newer than `task-<task id>`, your other panes can be left in `task-<task id>`. The next Start or Resume of the Task renames that tmux session to `task-<task id>-left` (then `task-<task id>-left-2`, and so on) and carries on; what runs there keeps running. One in which nothing runs any more is removed instead.

A Session that was already running when cdeck was upgraded is followed too, but keeps the tmux hooks it was launched with, which don't know of other Tasks' panes: don't move another Task's Claude into its `task-<task id>`.

## Starter skills at Start

If a Task's Project has [Starter skills](#settings) of the Agent the Start opens, the global ones and its own, **Start** and **Start fresh**, wherever they are offered, first ask which one to use: **No skill**, or one of the skills, in alphabetical order. One tap starts; **Cancel** starts nothing. Nothing is preselected or remembered. A button shows a skill's name without its plugin's, such as **pr** for `tools:pr`, unless two would look the same: those show their whole names. A Swap or **Stop it and continue** that the Start then asks for keeps the choice. With no Starter skills for the Project there is no question, and Resume never asks.

The chosen skill opens the new conversation: the [starting prompt](#comments-in-the-starting-prompt) is sent as `/<skill> ` (`$<skill> ` for Codex) followed by all of what it holds without a skill, so that the skill gets the Task's text. cdeck offers what is saved, without asking Claude Code, so a skill that is gone is still offered: Claude Code says in the Terminal that it doesn't know it, and **Start fresh**, once the Session is stopped or over, begins again. The server refuses a skill that is not switched on for the Task's Project and the Agent, as when it was switched off while the question was open.

**Don't switch on a skill or command whose own `!` shell lines include its arguments**, in any form, such as `$ARGUMENTS`, `$1` or `$ARGUMENTS[0]`: custom commands, `SKILL.md` skills and plugins' ones alike. The arguments hold the Task's text, including a Linked Task's Issue and Comments, which on a public repo others may have written. Where the allowed tools permit it, shell syntax in that text can then run, such as `; rm …` or `$(…)` (seen with a custom command using `$ARGUMENTS`, Claude Code 2.1.332 and `allowed-tools: Bash`; the other forms and kinds were not tried). `!` lines and fences written in the Task's text itself are escaped and not run. cdeck doesn't check this or restrict which skills you can switch on.

## Choosing a model

Wherever **Start** or **Start fresh** is offered, a **Model** list sits with it: in the Card's [**⋯** menu](board.md#more-ways-to-start), in the Task panel, in the [Focus view](focus-view.md) and in a Terminal whose Session has ended, as well as beside the **Start fresh** offered after a failed Resume. The list follows the Agent chosen for the Start (the Default Agent, with none chosen): it offers only that Agent's models, so Codex's list never shows Claude Code's and the other way round. Changing the Agent puts the list back on **Default**. **Default** comes first and is chosen until you change it. It says what it stands for, such as **Default (Opus)** or **Default (Claude Code's own)**, following that Agent's [Default model](#default-model); a Default model its Agent no longer offers counts as unset. An Agent that lists no models, such as Codex when it can't be asked, offers only **Default**. In the [phone layout](phone.md#phone-layout) the list is as tall as a button, so that it is easy to tap.

A chosen model is sent with the Start, and Default sends none. Default is then the [Default model](#default-model) of the Agent started, if one is set and still offered, and otherwise whatever that Agent would choose itself, from its own settings or the model last used. The server refuses a model that the Agent started isn't offered with (`unknown_model`), and then starts nothing.

The choice is not remembered: each list is **Default** again once its Start has opened the Session, and after a reload. It holds through the questions a Start can ask before it goes through: the [Starter skill](#starter-skills-at-start), a Swap and **Stop it and continue** all keep the chosen model.

The Task keeps the model its conversation was started with: the chosen one, or the Default model as it was at that Start, or none if neither was set. It is stored together with the conversation, under the same rules: once the launch succeeds, or as soon as cdeck sees that a prompt has been sent in the new conversation. **Resume** has no list and asks for no model: it runs with the stored one, so a later change of the Default model doesn't change a conversation already started. **Start fresh** stores its own. A Task whose conversation was started before cdeck kept models, or with no model at all, Resumes with none, leaving it to Claude Code. A switch made with `/model` inside the Session isn't seen by cdeck, so Resume goes back to the stored model. Resuming the conversation of a Run's Agent step runs with the Run's model, which the Task then keeps.

cdeck passes the model to `claude` as `--model`. It then takes out any `--model` of yours in `CDECK_CLAUDE_ARGS` for that launch, so cdeck's choice applies. With no model to pass, nothing is added and your `--model` is kept.

cdeck passes a Codex model as `-m`, before your own arguments. It then takes out any `-m`, `--model` (also as `--model=x` or `-mx`) and `-c model=...` (also `--config`) of yours in `CDECK_CODEX_ARGS` for that launch, so cdeck's choice applies; other `-c` options are kept. With no model to pass, nothing is added and yours are kept. Codex isn't asked whether it knows a model before launching, so a model it no longer has fails in the Terminal.

### How Codex models are listed

cdeck runs `codex app-server --listen stdio://` apart from your Sessions and sends `initialize`, the `initialized` notification and `model/list` for the visible models, asking again with each page's cursor until there are no more. No prompt or thread is sent, so no model call is made. The list depends on your plan and the Codex version, so cdeck keeps it in memory for 5 minutes and never stores it. If Codex is missing, logged out, doesn't answer within 10 seconds or fails, the list is empty and the pickers offer only **Default**; cdeck tries again after 30 seconds. A saved Codex Default model that is no longer listed is treated as unset when launching.

## Comments in the starting prompt

A new conversation is sent the starting prompt, after the [chosen skill](#starter-skills-at-start) if any: the Task's number and title (`Task T-42: <title>`), its body, [what Notes it has](#notes-in-the-starting-prompt) and, for a Linked Task, the Issue's link and its 3 oldest [Comments](comments.md#comments) that aren't hidden, each with its author and date (in UTC). Every line of a Comment is quoted with `> `, after a line telling Claude that the quoted text is what commenters wrote, so that a Comment can't pass for another one or for cdeck's own words. If there are more, it says how many and tells Claude to read them on GitHub. They are read from GitHub at each Start, **Start fresh** included, and never stored; Resume sends no prompt and reads none, and the Start of a Local Task reads nothing from GitHub.

The Comments, with their quoting and the line introducing them, take at most 50 KB of the prompt, or less where the title, the body and any [chosen skill](#starter-skills-at-start) leave less of the 131,071 bytes that can be passed to `claude`. One that doesn't fit is left out whole and counted among those to read on GitHub. If they can't be read in full within 10 seconds, the Start goes ahead and the prompt tells Claude to read them on GitHub; cdeck's log says why. (Should the rest of the prompt leave no room even for such a line, it is left out too.)

## Notes in the starting prompt

The [Notes](comments.md#categories-and-superseded-notes) of a Task are not sent in full. A Task without any has nothing about them in its prompt. Otherwise the prompt ends with:

- how many are current, counted by Category (`plain` for those without one), and how many are Superseded;
- the command that reads one, `cdeck task show T-42 --note <number>`;
- a line for each current Note: its number, Category, author, length in characters and first line.

```
Notes on this Task: 2 current (1 spec, 1 plain), 1 superseded. Their text is not here: read one with `cdeck task show T-42 --note <number>`, with the number after `Note`. In quotes is the first line of each, as its author wrote it.
- Note 241, spec, an Agent, 5210 characters: "# Spec: Export to CSV"
- Note 250, plain, the user, 64 characters: "Keep the old column order."
```

A first line is somebody's words, so it is put in quotes (with `"` and `\` escaped), stripped of control and formatting characters and cut after 120 characters. The whole takes at most 8 KiB, and no more than is left after the Task's text within what the Agent takes; it is taken before the Comments get their share. If not every current Note fits, the newest are listed and a line says how many older ones are not. If not even the opening line fits, with the one that counts those left out, nothing is said.

## Settings

**Settings**, under **More**, the three dots in the header (in its **Menu** in the [phone layout](phone.md#phone-layout)), is where you choose the **Default Agent** and the **Default model**, say which of your Agents' skills are **Starter skills**, those [offered at Start](#starter-skills-at-start), when the bars [offer Continue fresh](#continue-fresh-offer), and how much [memory each step](#memory-per-step) of a Run may use. **Back to board** leaves the page.

Each change is saved as you make it, and **Saved** then stands beside that control until you change something else or leave the page. If two changes overlap, only the one made last says so. One that fails says why under its control instead. A number is saved as you leave its field or press Enter: until then, and while it is refused, **Unsaved changes** stands beside it. Only the form of a [Backend](setup.md#backends) has a **Save**.

### Default Agent

The **Default Agent** section lists the installed Agents, Claude Code until you choose another. A change is saved at once. If the one you chose is not installed (or Codex is not logged in), Claude Code is the Default Agent meanwhile, so that a Start is never blocked; the choice is kept and applies again once that Agent is back. A Start that has no Agent chosen runs it, and the **Agent** lists of a Start come with it chosen.

### Default model

The **Default model** section comes after **Default Agent**, with one list for each installed Agent: **Claude Code model**, and **Codex model** when Codex is installed. Each Agent has its own Default model, and one Agent's never applies to another. A list offers **Claude Code's own** (or **Codex's own**), which leaves the choice to the Agent and your own settings, then each model that Agent offers: for Claude Code, Opus, Sonnet and Haiku. Codex's are the visible models it lists itself; if Codex can't be asked, its list shows only its own. A change is saved at once, and a model the Agent doesn't offer is refused (`unknown_model`). What was saved before Codex had its own is Claude Code's.

The Default model is what a Task or a Workflow of that Agent runs with when its model is left on **Default**, so wherever a model is chosen, **Default** says what it stands for, such as **Default (Opus)**, or **Default (Claude Code's own)** with none set. Those labels follow a change straight away. A Default model that its Agent no longer offers is shown as **<id> (no longer offered)**, still saved but treated as unset when a Session or an Agent step is launched, so that the Agent's own model is used.

### Continue fresh offer

The **Continue fresh** section sets [the offer in the bars](#the-offer-in-the-bars), one setting for every Project and every Agent that supports it:

- **Offer it in the bars**, on until you switch it off. With it off, no figure turns amber and the bars show no offer; the Task panel keeps the action.
- **Context use, in percent**, a whole number from 1 to 100, 70 until you change it. It is saved as you leave the field or press Enter, and anything else is refused under it. The percentage is of the auto-compact window, or of the model's whole window with auto-compact off, so the same figure can mean quite different amounts.

Both reach open pages without a reload. `GET /api/continue-fresh-offer` gives `shown` and `percentage`; `PUT /api/continue-fresh-offer/shown` and `PUT /api/continue-fresh-offer/percentage` set each, for you only: an Agent is refused with `agent_forbidden`, and anything but a whole number from 1 to 100 with `percentage_invalid`.

### Memory per step

The **Memory per step** section sets how much memory one step of a Run may use, with all it starts, in every Project ([what happens at the limit](workflows/spec.md#a-steps-memory-adr-0083)):

- **Limit the memory of each step**, on until you switch it off. The number is kept while it is off.
- **Limit, in GB**, a whole number from 1 to 1024, 8 until you change it. It is saved as you leave the field or press Enter, and anything else is refused under it.

A change applies to steps that start after it. Where no limit can be put on steps, as without systemd, the section says so and why. `GET /api/step-memory` gives `limited`, `gigabytes` and `problem` (why there is no limit here, or null); `PUT /api/step-memory/limited` and `PUT /api/step-memory/gigabytes` set the first two, for you only: an Agent is refused with `agent_forbidden`, and anything but a whole number from 1 to 1024 with `gigabytes_invalid`.

### Starter skills

Starter skills are kept for each Agent: a skill switched on for Claude Code is not offered when a Task is Started with Codex, and the same name can be switched on for both. With two or more installed Agents an **Agent** list above the sections chooses whose skills they hold, the default Agent at first; with one there is no list. Starter skills from before Agents were kept apart are Claude Code's. The rest of this section says Claude Code, and holds for Codex with its own listing.

The page has a **Global** section and one for each Project that isn't archived, which you expand by its name. Each skill has a box to switch it on or off:

- **Global** holds what Claude Code lists whichever Project it runs in, such as your own, plugin and claude.ai synced skills. A global skill is switched on once, for every Project; no Project can override it.
- A Project's section holds what Claude Code lists only in that Project's working directory, and switching one on is for that Project alone.
- Everything Claude Code lists gets a box, custom slash commands included, except what it marks as built-in.

A Project's Starter skills are kept when you archive it or change its working directory. One that Claude Code no longer lists is shown first, marked **Missing**, and can be switched off. If a Project's skill turns up in the global list, the global box takes over: once cdeck has seen it there, it removes that name from every Project's Starter skills, and the skill is a Starter skill only if switched on under **Global**.

#### How skills are listed

Skills are listed as you expand a section, and not again by themselves: **Global** each time you expand it, and a Project each time you expand it, which lists the global skills too, to tell the two apart. Every section starts collapsed, and nothing is listed for one you haven't expanded. To list again, collapse the section and expand it. If listing fails, the section says why, shows the Starter skills saved for it and lets you switch them off.

cdeck runs `claude -p`, found on its `PATH`, apart from your Sessions: in the Project's working directory, or for the global skills in an empty directory of its own (`global-skills`, beside [the exchanges](handoff-notes.md#where-a-note-comes-from)). It sends no prompt, so there is no model call, saves no conversation (`--no-session-persistence`), starts no MCP servers (`--strict-mcp-config`) and runs no hooks (those managed by an administrator still run). As with any `claude -p`, Claude Code asks no trust question about the directory, so list only Projects whose settings you trust. A listing is given up after 20 seconds.

`CDECK_CLAUDE_ARGS` doesn't apply to it, so skills added only through those arguments don't appear. cdeck asks for the list with the request the Claude Agent SDK uses, which is not a documented part of the command line: should a Claude Code update change it, the page says that listing failed.

#### How Codex skills are listed

cdeck runs `codex app-server --listen stdio://`, found on its `PATH`, apart from your Sessions, in the same directories as for Claude Code, and asks it for `skills/list`: one `initialize`, the `initialized` notification and the request, with no prompt, thread or model call. It takes about a second and is given up after 20 seconds. Skills Codex lists as disabled are left out; the rest, plugin skills named `plugin:skill` and Codex's own system skills included, each get a box. They are invoked as `$<skill>`. Codex asks no trust question of the directory here either, so list only Projects you trust.

## Session state

A running Card, in the Now strip too, the Task panel and each entry of the **Sessions** list show what the Session is doing and for how long, such as **Ready · 4 min**:

| State | Meaning |
| --- | --- |
| **Working** | Claude Code is busy with a prompt, with subagents it launched that are still running or waiting on background work they started, or with a `/compact` of yours. |
| **Needs input** | Claude Code can't go on without you: a permission prompt, a question, a plan awaiting your approval or an MCP server's request for input is unanswered, even if other work continues, or a turn has failed, such as on a rate limit, billing or server error. |
| **Ready** | A turn has ended with no subagent still running and no background work of a subagent's still going, a `/compact` of yours has finished with no work of subagents going, or a conversation has just been started, resumed or cleared, and Claude Code awaits your next prompt. |

Each state has its own colour, wherever it is shown: **Working** is blue, **Ready** green, and **Needs input** a filled amber label, to stand out. Green only ever means **Ready**.

A Session that has reported nothing has no Session state, and shows just **Running**, in the **Working** blue, as cdeck doesn't guess: for example, it is still at Claude Code's trust dialog, or was launched by an earlier version of cdeck. It keeps working as any other.

The state is what Claude Code reports through its hooks. It says nothing about whether the Task is finished, never moves a Task between Columns, and goes when the Session ends.

Subagents, background work and compaction count like this:

- A subagent's prompt reads **Needs input** like any other, even after the main agent's turn has ended. One unanswered prompt is enough, however busy the other agents are.
- A turn that leaves subagents running keeps the Session **Working**. So does one that leaves running a background shell or monitor a subagent started, as a subagent waiting on those isn't listed as running. As each subagent finishes in the background, Claude Code takes another turn to hear of it, and the Session reads **Ready** once a turn ends with no such subagent, shell or monitor left.
- A subagent that starts or resumes puts the Session to **Working**, even after the main agent's turn has ended, though not while something needs your input.
- The main agent's own background shells, such as a dev server, and its monitors don't count, nor do scheduled prompts: a turn that leaves only those behind reads **Ready**.
- The agents Claude Code runs for its own ends are ignored.
- `/compact` reads **Working** until it has finished, then **Ready**. It stays **Working** instead if a subagent, or a background shell or monitor a subagent started, was still going when it began, or started during it, even one that has ended since. A turn of the main agent's that ends with none left reads **Ready** as usual, and if it ends during the `/compact`, so does the `/compact`. It clears a failed turn and the main agent's prompts, though not a subagent's, which keeps the Session in **Needs input**. Automatic compaction clears nothing and leaves the state as it is.

**Needs input** lasts until nothing waits for you any more, and then the Session reads Working or Ready again:

- A permission prompt, a question or a plan is cleared once you have approved or answered it and what it asked about has run.
- An MCP server's request for input is cleared once you answer, decline or cancel it.
- The end of the main agent's turn clears its prompts, and those of subagents no longer running, though not a failed turn.
- The end of a subagent clears its prompts.
- Your next prompt, or a `/compact` of yours, clears a failed turn and the main agent's prompts.
- Starting, resuming or clearing a conversation clears every prompt, subagents' included, and a failed turn.

Claude Code doesn't report everything, so a few cases mislead:

- Answering **No** to a permission prompt, or dismissing a prompt or question with Escape, leaves **Needs input**, as Claude Code reports nothing then. If the turn stops there, your next prompt clears it. A subagent's stays until that subagent finishes its tool calls or ends, or a turn of the main agent's ends without it running.
- Interrupting Claude with Escape in the middle of a reply, with no prompt open, leaves **Working** until your next prompt, as Claude Code reports nothing then.
- After you approve a slow command, **Needs input** stays until the command has finished.
- A sandboxed command's request to reach the network shows only after about six seconds without your typing, as Claude Code reports it no sooner. The same holds for auto permission mode's own dialog, which also reads **Needs input** only after about six seconds without your typing (seen with Claude Code 2.1.332 against a stand-in API).
- If a sandboxed command times out while its network request is still on screen, the turn can end and read **Ready** with the request still shown (seen once).
- If a hook of your own answers an MCP server's request for input, **Needs input** stays until that batch of tool calls has finished (not tried).
- A tool call that can't prompt and is denied automatically may briefly read **Needs input**, with nothing to answer (not tried).
- When one agent makes several calls of the same tool at once, one that needed no approval can, on finishing, clear the prompt still waiting for another, so the Session doesn't read **Needs input** (not tried).
- A background shell or persistent monitor a subagent started that never ends, such as a dev server, keeps the Session **Working**, even after that subagent has finished. The Session then gets no Notification and isn't counted as [waiting on you](#waiting-on-you).
- If a subagent's background work ends and Claude Code reports nothing after it, or a resumed subagent finishes with no turn of the main agent's following, the Session stays **Working** until the main agent's next turn ends, and no Notification is sent.
- If a subagent, or its background work, ends without Claude Code reporting it, as an interrupted subagent may, a `/compact` of yours still reads **Working** once it has finished, and stays so until a turn of the main agent's ends. Another subagent finishing doesn't change that, though what it reports may show the leftover to be over, so that a later `/compact` reads **Ready**.
- A `/compact` of yours that is cancelled or fails leaves **Working** until your next prompt or the end of a turn of the main agent's (not tried).
- Other background work, such as workflows, teammates and cloud sessions, doesn't keep the Session **Working** once the main agent's turn ends. The end of that turn may also clear a prompt still waiting in such work (not tried; from reading Claude Code 2.1.332).

There is nothing to set up. cdeck passes its hooks to each Session it launches, with `claude --settings`: they run beside your own hooks, which keep running, and cdeck writes to no settings file of yours or of a Project. Each hook runs a small program with cdeck's Python, which records the state on Claude's tmux pane, so that it moves with it, and prints nothing. cdeck need not be running for that, so after a restart it shows the current state and how long it has really lasted. A Session keeps the hooks it was launched with, so one launched by an earlier version of cdeck may never read **Needs input**, not follow a `/compact`, or read **Ready** while a resumed subagent works.

### The main turn

A Session reads **Working** while subagents run, also once the main agent's turn is over. So beside the state, the hooks record whether that turn is over, which changes no state, sends no [Notification](notifications.md) and leaves the Desk alone:

- **Over** once the turn ends, also when it fails, once a conversation is started, resumed or cleared, and once a `/compact` of yours has finished.
- **Under way** from a prompt, including the one Claude Code sends itself when background work finishes, from a tool call of the main agent's, and while a `/compact` of yours runs.
- A subagent's events and automatic compaction change nothing.

They also record since when that holds, by which cdeck tells a turn that has ended from one before the last prompt. [Continue fresh](#continue-fresh) goes by it.

### Codex Sessions

A Codex Session reports the same three states, from the events Codex's hooks report, which cdeck passes with `codex -c hooks.<Event>=…` and `--dangerously-bypass-hook-trust`, for that launch only. They run beside your own Codex hooks and write to no file of yours.

- **Working** from the moment you send a prompt, and again once an approval is given and the tool runs.
- **Needs input** while an approval prompt is unanswered. A tool starting or finishing clears it.
- **Ready** when a turn ends, and when you interrupt one with Esc, for which Codex reports no end of turn but an interrupt.

Codex has no subagents or background work to count. A Session has no state until you send its first prompt, as Codex reports nothing before it (so a [New session](#new-session) shows **Running** until then), and a conversation is learned from the same prompt: it is the one Resume continues. A plain-text question from Codex shows as **Ready**, and so does a turn that failed, as Codex reports no failure to tell it from a turn that ended. If you answer **No** to an approval, the Session reads **Needs input** until the turn ends, which it does soon. [Notifications](notifications.md) follow from the state as for Claude Code.

## Continue fresh

**Continue fresh** ([ADR-0072](adr/0072-continue-fresh-clears-the-running-conversation-instead-of-restarting-the-session.md)) has the Agent of a live Session write a handoff, clears its conversation and goes on with the Task from that handoff, in the same Session. You start it; from a percentage of Context use you set, [the bars offer it](#the-offer-in-the-bars).

The [Task panel](board.md#the-task-panel) has the button for any live Claude Code Session, with the Session's **Context** after it, as **Ctx 42%** at every width; assistive technology hears **Context 42%**. The figure is amber exactly when the one in [the bars](#the-offer-in-the-bars) is, with **Context is getting full** for assistive technology, and the button stays as it is. It follows Context as it changes, without being announced, and is left out while Context is unknown. A Codex Session has the figure there with no button, never amber.

### When it can be pressed

`GET /api/sessions` gives each live Session `continue_fresh`: whether Continue fresh can be pressed on it (`available`) and, if not, a `refusal` with a `code` and a `message` to show. Where several apply, the first of these is given:

| `code` | When |
| --- | --- |
| `agent_unsupported` | The Session's Agent doesn't support it: Codex. |
| `watch_off` | The Session watch is off (`CDECK_SESSION_WATCH_ENABLED=false`), so cdeck can't follow the Session. |
| `no_key` | An earlier version of cdeck launched the Session, so it saves no replies. Stop and Resume it. |
| `under_way` | One is under way on the Session already. |
| `needs_input` | The Session is in **Needs input**, a failed turn included. |
| `mid_turn` | The main agent's turn is under way. A Session that doesn't report it, as one launched by an earlier version of cdeck until a hook of this version says, can be pressed only in **Ready**. |
| `note_not_sent` | The conversation was cleared and the Note [didn't get through](#sending-the-note-again). |

Claude Code reports nothing as you interrupt it with Escape, so after an interrupted reply the turn still counts as under way, and the refusal stays `mid_turn`, until a later turn ends or a conversation is started, resumed or cleared.

### Writing the Continuation Note

**Continue fresh** is one press that runs to the end by itself: the Agent writes a handoff, cdeck saves it on the Task as a Note, clears the conversation and sends the fresh one the Task with that Note, in the same Session and Terminal. The button in the Task panel shows for a Task with a live Session of an Agent that supports it, and is disabled, with the reason under it, while it can't be pressed. The keyboard focus stays on it as it changes, and comes to it from **Cancel** when **Cancel** goes while it has the focus. Both buttons are gone while the Sessions can't be read, and focus that was on one of them is on the button again once they can, unless you have moved it or pressed elsewhere on the page meanwhile. While one is under way, every open page shows how far it is:

| The button reads | `state` | What is going on |
| --- | --- | --- |
| **Writing the handoff…**, with **Cancel** | `writing_handoff` | The Agent writes the handoff, then cdeck saves it. |
| **Waiting for the turn to end…**, with **Cancel** | `ending_turn` | The Note is saved, and the Agent is answering [background work that reported back](#what-comes-in-meanwhile) meanwhile. |
| **Clearing the conversation…** | `clearing` | cdeck has typed `/clear` and waits for the new conversation. |
| **Sending the Note…** | `sending_note` | cdeck waits until the fresh conversation can take the prompt with the Note, types it and waits until the Agent reports it as sent. |

Then **Continued from the Continuation Note.** stands under the button (`done`) until the next press or the Session's end.

A press types cdeck's own prompt for a handoff into the Session, the same for every Project. It asks for the goal and where the work stands, what you asked for in your own words with your corrections and rules, what was decided, what didn't work, the next steps, uncommitted changes, the skills in use (to be loaded again first) and the background work still running, with times given as clock times. It asks the Agent to refer to Notes on the Task by their numbers. A half-typed draft of yours is kept, over all three things cdeck types. If you have stashed a draft yourself, the pane is too narrow to tell, or [the Agent asks for input meanwhile](#typing-into-the-session), it isn't sent and the press is refused with the reason. The reply to that prompt becomes a Note by the Agent, whole, if it opens with the line `# Continuation Note` and says something below it. It has the [Category](comments.md#categories-and-superseded-notes) `continuation`. Older ones stay, and cdeck marks the current ones as Superseded by the new one.

Writing the handoff has no time limit. It stops with the reason under the button, saves no Note and leaves the Session as it is, when:

| `code` | What happened |
| --- | --- |
| `cancelled` | You pressed **Cancel**. That ends cdeck's waiting only: the Agent isn't interrupted, and nothing is typed. |
| `other_prompt` | Another prompt was sent before the handoff was saved, such as one of yours. |
| `turn_ended` | The turn failed, or ended without a reply, as when you clear the conversation. |
| `needs_input` | The Session went to **Needs input** before the handoff was written, for a subagent's prompt too. |
| `not_a_handoff` | The reply doesn't open with the heading. |
| `note_not_saved` | The Note couldn't be saved, such as one over 200,000 characters. |
| `cdeck_failed` | cdeck couldn't read what the Session saved, or the Session saved nothing of the handoff's turn. |

### Clearing and going on

cdeck clears the conversation once the main turn has been over for a second. Claude Code reports what ended in the background within a tenth of a second after a turn, which begins the next one, and what cdeck types into a turn could answer a permission prompt of it. While a turn is under way it waits, without a time limit, until you press **Cancel**.

The prompt to the fresh conversation is what a Start sends for the Task, with a Linked Task's Comments read as a Start reads them and without a Starter skill (its [list of Notes](#notes-in-the-starting-prompt) leaves out the Continuation Note), then the whole Note, then [what came in since](#what-comes-in-meanwhile), then a few lines that say to go on from the Note, that the conversation was cleared, not to start the background work listed there again, and that its results still arrive and are the Agent's own.

It stops with the Note saved and nothing cleared (`stopped`, with the `note_id`), and the reason says so, when:

| `code` | What happened |
| --- | --- |
| `cancelled` | You pressed **Cancel** before `/clear` was typed. Later a Cancel changes nothing. |
| `other_prompt` | A prompt of yours was sent since the handoff prompt. |
| `other_conversation` | The Session is in another conversation, as when you typed `/clear` yourself. The Note isn't sent there. |
| `mid_turn` | The main agent is at work again though no prompt was sent, as during a `/compact` of yours. |
| `needs_input` | The Session is in **Needs input**, such as for a permission the Agent asks for as it answers a report. |
| `clear_not_typed` | `/clear` couldn't be sent, as when you stashed a draft meanwhile or the Agent asked for input just then. |
| `cdeck_failed` | cdeck failed, such as at putting the next prompt together, or can no longer tell what came in after the handoff. |

After `/clear` is typed, the Session has 10 seconds to report a new conversation. If a turn is under way, as when a report came in just as `/clear` was typed, Claude Code queues it until that turn is over, and the time doesn't run. If the Session doesn't report one in time, it stops with `not_cleared`: cdeck can't tell whether the conversation was cleared, so look in the Terminal. Nothing more is typed.

If a turn is under way in the new conversation, as when a background result arrived first or a prompt of yours was queued behind `/clear`, cdeck waits until it has been over for a second, however long it takes. After an interrupted turn, which Claude Code doesn't report, it waits until a later turn ends. Then it types the prompt and gives the Agent 10 seconds to report it as sent. Should a turn begin just then, the Agent queues the prompt, and the time doesn't run until that turn is over.

### Typing into the Session

From cdeck's last look at a Session to the Enter that sends a prompt it takes one to two seconds, in which a subagent can ask for a permission. The Enter could then answer it. So tmux looks at the reported state itself, in one go with each thing cdeck does: pressing `Ctrl+S`, pasting and pressing Enter. In **Needs input** nothing more is pressed, and the reason says so. If the text was pasted already it may still stand in the prompt, so delete it there, and what you had typed yourself may be stashed until your next prompt.

What Claude Code 2.1.358 does with a permission prompt of a subagent open, when each is typed into it all the same:

| Typed | What happened |
| --- | --- |
| Enter alone | The permission was given. |
| `Ctrl+S` with nothing in the prompt, a paste, Enter, as cdeck types | The paste was lost and the permission was given. |
| A paste, then Enter | The text went into the prompt and was sent. The permission prompt stayed. |
| Enter, with the text pasted before the permission prompt came | The text was sent. The permission prompt stayed. |

What remains is the moment between the permission prompt appearing and the hook having reported it, a small fraction of a second.

### Sending the Note again

If the prompt doesn't get through after the conversation was cleared, the progress is `note_not_sent`, and in place of **Continue fresh** the panel shows the reason and **Send the Continuation Note**:

| `code` | What happened |
| --- | --- |
| `needs_input` | The Session went to **Needs input** before the prompt was typed, so nothing was. |
| `prompt_not_typed` | The prompt couldn't be sent, such as with a stashed draft, or as the Agent [asked for input](#typing-into-the-session) just then. |
| `not_confirmed` | The Agent didn't report it in time. Look in the Terminal before you send it again. |
| `cdeck_failed` | cdeck failed to send it. |

It sends the same kind of prompt, without a handoff and a clear, with the Task's newest current `continuation` Note. The heading only tells whether a reply is a handoff. `POST /api/tasks/{id}/continue-fresh/send-note` does it, and is refused with `nothing_to_send` unless the progress is `note_not_sent`, with `mid_turn` or `needs_input` while the Agent is at work or waits for you, so that a queued prompt isn't sent twice, and with `no_note` if there is no current one, as it was marked as Superseded or deleted. The reason shown says to take its mark off, if it is still on the Task.

It passes on [the same things](#what-comes-in-meanwhile), and waits for a turn under way as before. The offer goes once a prompt is sent in that conversation after the failure: if it is the one with the Note after all, the progress reads `done`, and otherwise it is gone. That holds too if you send one while cdeck puts its prompt together, which is then not typed. A report of background work doesn't count.

### What comes in meanwhile

A subagent or shell that ends makes Claude Code send a prompt of its own, which isn't taken for one of yours: an `<agent-message>` for a subagent, a `<task-notification>` for a shell, and nothing else in it. If you send such a text yourself, it counts as background work. What becomes of it depends on when it comes:

| It reports | What happens |
| --- | --- |
| Before the handoff prompt | The Agent knows of it as it writes the handoff. |
| From then on, until the conversation is cleared, also while `/clear` is being typed | The Agent answers it in the old conversation. cdeck waits for that turn, then gives the fresh conversation the report after the Note. |
| In the fresh conversation | It is there already, so it isn't repeated. |

**A prompt of yours** stops it, until `/clear` is typed. One sent later can't stop it any more. If the old conversation still gets it, it is passed on like a report, marked as yours: with the Agent's answer, or, without one, with the request to do now what it asks. One you send behind the queued `/clear` goes to the fresh conversation by itself, before the Note.

Each is passed on once, in the order they came, word for word, with what the Agent answered to it, under a heading that says it came in after the Note and wins over it. Several can be answered by one reply, which then stands after the last of them. The Note itself stays as the Agent wrote it. The handoff prompt asks the Agent only to acknowledge such a report, but it may act on it all the same: its answer then says what it did.

To know all this, Claude Code's hook keeps a **log of turns** for each Session: every prompt of the main agent with its time and conversation, and the reply with its time once the turn ended with one. A prompt sent during a turn is logged as it is typed. If the turn doesn't take it in, the log has the reply to that turn with it until its own comes, and one behind `/clear` is logged again in the fresh conversation; cdeck allows for both. It holds the last 50, and at most 2 million characters. It is the file `<the Session's key>.turns` beside the [saved exchange](handoff-notes.md), readable only by you, and is removed once the Session has ended. The hook logs every prompt alike; cdeck tells what is a report.

A log that can't be read, or that no longer goes back to the handoff prompt, may hide a report. Before the clear that stops it, as `cdeck_failed`. After the clear the Note is sent with what was seen until then, and the prompt tells the Agent that something may be missing, so that it checks on the work the Note lists before it waits for it. In a Session launched by an earlier version of cdeck the log begins with the first prompt after the update, which is enough, as only what follows the press counts.

### Other things to know

If the Session ends at any point, nothing more is typed, and a page that was showing the progress says so where the button was. A Note already saved stays.

- **An interrupted turn:** interrupting it with Escape isn't reported, so it goes on reading **Writing the handoff…** or **Waiting for the turn to end…** until you press **Cancel**, or your next prompt stops it. No Note is saved from an interrupted handoff. If you press Escape in a turn that holds up `/clear`, it reads **Clearing the conversation…** until the conversation clears or a later turn ends. Dismissing a prompt with Escape leaves **Needs input**, which has stopped it already.
- **Background work goes on through the clear**, a subagent and a shell of the main agent's alike, and its result arrives in the fresh conversation.
- **Which reply is meant** is told by the prompt it answers and by its time, so an earlier handoff is never saved again. Claude Code reports a long pasted prompt inside `<pasted_content>`, with tabs made spaces, accents composed, invisible characters left out and such tags in the text itself escaped (seen with 2.1.358). So cdeck compares only the letters and digits. The log is only read, so the [Handoff note](handoff-notes.md) at the Session's end is made as ever, from the last exchange, which may then be the handoff.
- **After a restart of cdeck** nothing goes on by itself: the progress is kept in memory only, and belongs to the one Session. From when cdeck is told to stop, it begins no `/clear`, so a conversation not yet being cleared is left as it was. A restart between the clear and the prompt leaves a fresh conversation with nothing sent in it; the Task panel still has the Note.
- **Claims and Resume:** it is the same Session, so it keeps its [Claims](task-command.md#claims), and once the prompt is sent, Resume continues the fresh conversation.

`POST /api/tasks/{id}/continue-fresh` presses it and `DELETE` cancels it, for you only: an Agent is refused with `agent_forbidden`. How it goes is in `continue_fresh.progress` of the live Session: `null`, or a `state` (`writing_handoff`, `ending_turn`, `clearing`, `sending_note`, `done`, `stopped` or `note_not_sent`), the `reason` of the last two, the `note_id` of the Note, once saved, whether a Cancel would still count (`can_cancel`), and when it was pressed (`pressed_at`, the same until it ends, which tells it from the one before). The Session watch looks at it each time it looks at the Sessions.

### The offer in the bars

The bar of the [Terminal](terminal.md#terminal) page and of the [Focus view](focus-view.md#focus-view) offers Continue fresh once the shown Task's **Context** is at or above the percentage in [Settings](#continue-fresh-offer), 70 until you change it: the figure turns amber, assistive technology hears **Context is getting full** after it, and **Continue fresh** appears as the icon of a note that names itself in a tooltip: beside the figure, or in the [phone layout](phone.md#the-focus-view-and-the-terminal-page) at the end of the figures' row. It comes and goes by itself as Context changes, and goes while Context is unknown. It has no dismiss, shows on no Card and not on the Desk, and sends no [Notification](notifications.md). A Codex Session has neither.

The tooltip shows on hover, on keyboard focus and by holding the icon, which doesn't press it. It says **Continue fresh** and, while the figure is amber, **Context is getting full**. While the button can't be pressed it stays, dimmed, and the tooltip says why instead. Either is read out with it.

Whatever the percentage and with the offer switched off, the bar shows one that is under way, and one that failed, until the next press or the Session's end. While one is under way, a line under the bar says what is going on, and the icon changes:

- While it can be cancelled, it is a cross, **Cancel Continue fresh**, dimmed and named **Cancelling…** while the Cancel is sent.
- Once it is too late, it is the note again, dimmed, with what is going on in its tooltip.

The second tap of a double tap on the icon does nothing, so that it can't cancel what the first one started. The reason one failed, or a press was refused, is in the line under the bar too. A refused Cancel is dropped, here and in the Task panel, once that one is no longer under way, a refused **Send the Continuation Note** once the Note no longer waits to be sent, and a refused press of Continue fresh once a later one is under way, for instance one pressed from another device, or has ended without the page seeing it under way. One whose progress is gone before the page reads the Sessions again, as after a restart of cdeck, goes unnoticed. If the Note [didn't get through](#sending-the-note-again), the icon goes and **Send the Continuation Note** is in that line, below the reason. Of one you cancelled, or that went well, it says nothing: only assistive technology hears it. The keyboard focus stays on the icon as it changes. It moves to the icon from **Send the Continuation Note** once that is pressed, and to that button if the Note fails to get through again. When the Session ends the bar drops it all; the Task panel is what says that the Session ended while the handoff was being written.

While the [on-screen keyboard is open](phone.md#while-the-on-screen-keyboard-is-open), none of this shows.

## Context use and plan limits

The bar of the [Terminal](terminal.md#terminal) page and of the [Focus view](focus-view.md#focus-view) shows how much is used, in whole percent, such as **Context 42% · 5h 12% · Week 30%**:

The Terminal page's bar leaves some of them out in a [narrower window](terminal.md#terminal).

The Task panel shows the **Context** of the Task's live Session too, [beside Continue fresh](#continue-fresh), but no plan limits.

| Figure | Meaning |
| --- | --- |
| **Context** | The context window of the shown Task's Session. |
| **5h** | Your account's 5-hour limit. |
| **Week** | Your account's 7-day limit. |

Claude Code and Codex have plan limits of their own, so each Agent's are kept and shown apart. A limit is taken from the latest report of a live Session of that Agent only, and the other Agent's Sessions never change it. While only one Agent has limits to show, the figures read as above; once both do, each is named by its Agent, such as **Claude Code 5h 12% · Claude Code Week 30% · Codex 5h 3%**, the shown Task's Session's Agent first. In the [phone layout](phone.md#the-focus-view-and-the-terminal-page) the labels are short, **Ctx 42% · 5h 12% · Wk 30%**, and with more than one Agent only the first figure of each is named, such as **Claude Code 5h 12% · Wk 30% · Codex 5h 3%**; assistive technology hears them in full. The Session state leads the readout there, and shows even when no figure is known. Hover a figure of a limit to see when it resets, such as **Resets 14:30** (with the weekday if that is not today). `GET /api/sessions` gives each Session's `agent` beside its `usage`.

The figures are the ones Claude Code gives its [status line](https://code.claude.com/docs/en/statusline), and cdeck reads no transcript and asks no service for them. The limits are the account's, so each is taken from whichever live Session reported it last, and the Focus view shows them even while the current Task has no Session, as long as another live Session has reported them. A report counts as new for a limit only if its figures differ from the Session's last ones. Changes show [without reloading](board.md#live-updates), and a limit goes within a few seconds of its reset time. While the [on-screen keyboard is open](phone.md#while-the-on-screen-keyboard-is-open), the readout is hidden.

Anything unknown is left out, and with nothing known there is no readout:

- A Session has reported nothing until you have accepted Claude Code's trust dialog.
- **Context** is unknown until the first response of a conversation, and after a `/compact` until the next one.
- A Codex Session's **Context** comes from its [hook events](#codex-sessions), not a status line: at each event cdeck's hook reads the end of the conversation file Codex names in the event for its last `token_count` and takes the last model call's tokens over the model's context window. So it changes only at an event (a prompt, a tool, the end of a turn), not while the model works. A file that is missing, can't be read, has no `token_count` or holds one that isn't understood leaves the figure as it was; the hook reads only the end of the file, and finds none farther back than 8 MiB.
- A Codex Session's **5h** and **Week** are the primary and secondary windows of the last `token_count`, read at the same events as its Context, with the reset time in epoch seconds. A window the file doesn't give stays as it was.
- **5h** and **Week** of Claude Code appear only for claude.ai subscribers, or behind a gateway with a spend limit, after a Session's first response, and either can be missing on its own.
- A Session launched by an earlier version of cdeck reports nothing, nor does one where `disableAllHooks` or managed settings keep cdeck's status line command from running. A `statusLine` in managed settings wins over cdeck's.
- Nothing is kept once the Sessions that reported it have ended.

To get the figures, cdeck passes each Session a `statusLine` command of its own, in the same `claude --settings` as its hooks. That replaces yours for the Session, so cdeck's command records the figures on Claude's tmux pane and then becomes yours: the one Claude Code would have run, from a `--settings` in `CDECK_CLAUDE_ARGS`, the local settings (`.claude/settings.local.json`, at the top of the main checkout or else in the working directory), the Project's (`.claude/settings.json`) or your own (`settings.json` in `CLAUDE_CONFIG_DIR`, or else `~/.claude`), in that order. It gets the same input and environment, and what it prints and how it exits reach Claude Code unchanged. Its other options, such as `padding` and `refreshInterval`, are those it had when the Session was launched, while edits to the command apply to a running Session. cdeck changes none of these files.

With no status line of your own, cdeck's prints nothing. Claude Code still treats a status line as set up, and so hides some footer hints, such as `? for shortcuts`.

Claude Code heeds only one `--settings`, so cdeck combines one in `CDECK_CLAUDE_ARGS` with its own: your hooks run beside cdeck's, and your other settings apply. A file given that way is read as the Session is launched, and the combined settings are saved, readable only by you, in `settings` beside [the exchanges](handoff-notes.md#where-a-note-comes-from), until a later launch finds that Session ended. A Start or Resume fails if it can't be read as JSON.

## Waiting on you

A Session in **Needs input** or **Ready** is waiting on you. cdeck shows them, across all Projects, so that you notice them from anywhere:

- The [Desk](desk.md#needs-you) lists them, and its header button counts them with the Runs that need you.
- The browser tab title reads like **(2) cdeck**, and has no count when none is waiting.

A Session counts for as long as it is in either state, whether or not you have looked at it, in the browser or with `tmux attach`. The count drops once Claude Code gets going again, within the limits of what [Claude Code reports](#session-state). A [Notification](notifications.md#what-notifies) already shown for it is closed in every enabled browser then, or when the Session ends.

The **Sessions** list puts those in Needs input first, then Ready, then Working, then those that show only Running. Within each group the Session longest in that state comes first, and among the Running ones the one that started earliest, so the top entry is where to go next.

All of this follows [changes](board.md#live-updates) without reloading.
