# Limiting where the wheel acts in a read-only Terminal

A read-only Terminal passes every turn of the mouse wheel to tmux, wherever on the screen it lands. cdeck does not drop the turns that land on tmux's status line, its pane borders or anywhere else outside a pane.

## Why this is out of scope

With tmux's default bindings, the wheel over the status line switches to the previous or next window (`WheelUpStatus` and `WheelDownStatus`), and that holds in tmux 3.4 and 3.6 alike. A Terminal attaches to the Session's own tmux session, so the window it switches to is the one every viewer of the Session then sees: other Terminals, interactive ones included, and anyone joined with `tmux attach`.

This only matters when the Session has more than one window, which means one you opened yourself. With only the Agent's window there is nothing to switch to.

Read-only guards against slips, such as a stray keypress answering a permission prompt, and not against anyone who can reach cdeck. A wheel turn that changes the window changes nothing in the Agent's conversation and is undone with another turn. The ways of stopping it all cost more than that:

- Dropping turns by where they land means cdeck tracks the status line's height (`status`, up to five lines) and place (`status-position`) for each Session, which you can change at any time, as well as whatever your own config binds the wheel to over borders.
- Changing tmux's key bindings, or turning the status line off, goes against cdeck leaving your tmux config, status bar, key bindings and server-wide options as they are.

`docs/terminal.md` says what the wheel does in a read-only Terminal.

## Prior requests

- #67: "The wheel over the tmux status line switches windows, even in a read-only Terminal"
