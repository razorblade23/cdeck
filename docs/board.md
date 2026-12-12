# Board

The Board is at `/board`; cdeck opens on the [Desk](desk.md) at `/`.

## Project colours

Each Project has a colour, one of six, assigned automatically: there is nothing to choose, and it stays the same across reloads, browsers and renames. Projects created one after another get different colours, and beyond six the colours repeat. It shows, in both layouts:

- as a stripe down the left of each of the Project's Cards, in every Column;
- as the tint of the Project's name on a Card that shows it, as those in **Now** do;
- as the border of the Project switcher, wider on the left, in the colour of the Project selected in it, on every screen that shows it.

## Board layout

A wider window shows **Now** across the top and **Next**, **Later** and **Done** side by side below it. **Now**'s Tasks sit side by side too, the top one on the left, in columns of equal width, and a single Task takes the full width. Where the window has no room for them side by side, they wrap onto further rows. In the phone layout they stay stacked.

Each Column's heading carries the number of its Tasks, none at zero; **Now**'s carries its WIP status instead, in amber when over the target. In the phone layout the tabs carry the counts. An empty Column shows a dashed outline where a Card can be dropped.

## Live updates

An open page keeps up with the board by itself, without reloading. A change made in another tab or on another device, the result of a Sync, a change of [Session state](sessions.md#session-state), and a Session that appears or ends, however it ends, show within about a second.

cdeck checks tmux for Sessions once a second for as long as it runs, and each page holds one connection to it (`GET /api/events`, server-sent events) over which it is told that something changed; the page then fetches what it shows again, [Comments](comments.md#comments) and [listings of skills](sessions.md#how-skills-are-listed) excepted. After a lost connection or a restart of cdeck, the page reconnects and catches up by itself. As a safety net, each page also fetches again every 60 seconds while it is visible, so that the board keeps moving should that connection be broken.

`CDECK_SESSION_WATCH_INTERVAL_SECONDS` sets the pause between two checks of tmux, and `CDECK_SESSION_WATCH_ENABLED=false` turns them off, which leaves a Session that ends by itself to the slow poll, stops the [Notifications](notifications.md#notifications) about Sessions and keeps cdeck from noticing such an end to [remove a Done Task's Worktree](worktrees.md#removal-on-done). [Handoff notes](handoff-notes.md#handoff-notes) are written all the same, as cdeck looks for the exchanges of ended Sessions apart from these checks, though just as often.
