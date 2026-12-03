# Setup

## Requirements

Python 3.12+, uv, Node 24+, tmux. [Parallel Sessions](worktrees.md#parallel-sessions) needs git 2.31 or newer. Sessions need [Claude Code](https://claude.com/claude-code) (`claude`). Syncing Issues needs the [GitHub CLI](https://cli.github.com/) (`gh`), logged in with `gh auth login`.

## Running it for real

```sh
make serve          # builds the frontend, then serves everything on :8420
```

Settings come from `CDECK_*` environment variables or `backend/.env` (see `.env.example`).

cdeck has no login and listens on `127.0.0.1` unless `CDECK_HOST` says otherwise.

### Allowed hosts

cdeck only answers for host names on its allow list, so that other websites open in your browser can't reach it, by DNS rebinding included. `localhost`, `127.0.0.1` and `::1` are always on it. `CDECK_ALLOWED_HOSTS` adds more, separated by commas, each without a scheme or port:

```sh
CDECK_ALLOWED_HOSTS=machine.tailnet-name.ts.net
```

This covers the whole app: API, pages and WebSockets. A request for any other host name is refused, and so is a request from a page whose origin differs from the host name and port the request is for. If you point `CDECK_HOST` at another address and browse to it, add that address (or the name you use for it) too.

### Over Tailscale with HTTPS

[`tailscale serve`](https://tailscale.com/kb/1312/serve) gives cdeck an HTTPS address on your tailnet while it keeps listening on localhost only. Browsers allow clipboard access over HTTPS, but not over plain HTTP to another machine.

1. Enable [HTTPS certificates](https://tailscale.com/kb/1153/enabling-https) for your tailnet. This publishes the machine and tailnet names in public certificate logs.
2. Set `CDECK_ALLOWED_HOSTS` to this machine's full Tailscale name, such as `machine.tailnet-name.ts.net`, and restart cdeck.
3. Run `tailscale serve --bg 8420`, then open `https://machine.tailnet-name.ts.net`.

Anyone on your tailnet who can reach that address can use cdeck. Use `tailscale serve`, never `tailscale funnel`, which publishes it to the internet.

## Under systemd

By default (`KillMode=control-group`), stopping a service also kills a tmux server that the service started, and every Session with it. To keep Sessions alive when cdeck stops or restarts, set this in the unit:

```ini
[Service]
KillMode=process
```

Also check the unit's `PATH` (it often lacks `~/.local/bin`, where `claude` may live), and don't set `PrivateTmp=true`: cdeck and the tmux server must see the same temporary directory.

## Security

cdeck is for one user and has no login. Its terminal endpoints are effectively a shell on this machine. Bind to localhost or a Tailscale address only, and never expose the app publicly.
