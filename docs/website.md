# The public docs

The site for people who use cdeck, in [`website/`](../website/), published at <https://razorblade23.github.io/cdeck/>.
It is written apart from these docs ([ADR-0069](adr/0069-the-public-docs-are-written-apart-from-docs.md)), with the skill `writing-public-docs` (`.claude/skills/writing-public-docs/`).
A merge to `main` that touches it publishes it; [what a Pull request checks](testing.md#the-public-docs) is in Testing.
The app links to it with **Documentation** at the head of the Settings page; the address is in `frontend/src/docsSite.ts`.
Preview it with `cd website && npm ci && npm run dev` (or `make site`).
Build it with `npm run build` (or `make site-build`), which also fails on a broken internal link.
The field tables of the Step pages and the Grants page come from `backend/src/cdeck/workflows/schema.json`.

## Pictures and videos

`make site-media` makes every still and video of the site into `website/src/assets/`, to be committed; `make site-media ONLY=steps/gate` remakes one shot, or all below a folder.
It builds the frontend and runs a throwaway cdeck (`scripts/preview.sh`) with the invented Pantry sample Project and a stand-in Agent, so it never touches your cdeck and runs no `claude` or `codex`.
Run it by itself: beside other heavy work, or a second run of it, a page can take longer than a picture waits.
It needs `uv sync` in `backend`, `npm ci` in `frontend`, Node 22.13 or newer, ffmpeg with libx264, and Chromium. CI doesn't run it.
An Agent step can run it too, with Grants that let it read Node and Chromium, reach the package registries and use Unix sockets.
A shot is one file below `website/media/shots/`, named as its picture is: `shots/steps/gate.mjs` makes `assets/steps/gate.png`.
It gives the `page`, what must be on it before the picture (`ready`), and as needed a `viewport` (`desktop` or `phone`), a `size`, an element to `clip` to and `actions` (`click`, `type`, `wait`, `scroll`, `pause`).
With `video: true` the actions are recorded, and one of them, `{ still: true }`, takes the still shown to readers who turn motion off.
A video lasts 5 to 15 seconds and is at most 1 MB, or the command fails.
Videos are made after the stills, one at a time, so a video that changes something should use a Task no other video needs.
The sample is in `website/media/seed.mjs` and `website/media/pantry/`; the Gate page shows `pantry/workflows/plan-first.yaml` from there.

### Other samples

A shot can name another sample than Pantry's own with `sample`, a file in `website/media/samples/` that exports `seed`.
Each sample gets a cdeck of its own, so that what one adds to the Board shows in no other's pictures; `setUp` in `seed.mjs` gives it the Project to begin with.
How many Tasks its Now holds is set in `website/media/make.sh`.
The samples `sessions`, `parallel` and `one-session` have live Sessions, whose Terminals replay recordings of real ones (`website/media/recordings/`), so making the pictures needs no login.
A shot of theirs puts a Session at a moment with `replay: { task, to }`, where `to` is a second of the recording, `end`, or a Session state; as an action of a video, with a `speed` too, it plays there.
A recording has a width and a height of its own: the command prints the size of the open Terminal beside each still, and a shot's `size` should give it the 130 × 38 they were recorded at, or 43 × 44 on a phone.

### Recording Sessions again

Record them again only when Claude Code looks different or the scenes change, as it runs the real `claude` with your login and uses some of your plan:

1. `sh website/media/record.sh DIRECTORY`, with a directory outside the repository. `SCENES='cook-times run'` records only those; the scenes are in `record.mjs`, their Tasks in `samples/sessions.mjs`. It takes about two minutes, and runs no Agent unless `cdeck` in a Session reaches the throwaway cdeck. A Session that asks for something its scene doesn't expect is said to end `needs_input`: record that scene again.
2. `python3 website/media/scrub.py DIRECTORY NAME ORGANISATION`, with the words of your Claude account. It takes the paths and the plan out, looks for anything personal on every screen and in the file, and writes `recordings/` only for those without.
3. `make site-media ONLY=sessions`, and look at the pictures.
