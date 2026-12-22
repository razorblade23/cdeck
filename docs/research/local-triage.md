# Local models for triage

The go/no-go experiment for #384: can a model running in Ollama on the dev server set a Task's Track well enough to run triage before Claude does? Run on 2026-12-11.

**Verdict:** `gemma4:e4b`, called directly (not through Claude Code) with the revised prompt below, passes the bar narrowly at 80%. `gpt-oss:20b` doesn't pass either way. The Claude Code path is out for both models on this machine.

## Setup

- **Machine:** CPU only (an Intel UHD 630 that Ollama doesn't use), 12 threads, 30 GB RAM. Ollama 0.40.21, run at `nice` 10 with a 32k context.
- **Models:** `gemma4:e4b` (6.6 GB) and `gpt-oss:20b` (13 GB). Measured speed:

  | Model | Reading the prompt | Writing the answer | Cold load |
  |---|---|---|---|
  | `gemma4:e4b` | ~97 tokens/s | ~11 tokens/s | 16 s |
  | `gpt-oss:20b` | ~43 tokens/s | ~4.6 tokens/s | 33 s |

- **Two paths:**
  - **Through Claude Code.** cdeck's own step builder (`stepping.build`) makes the command, with the real `/triage` skill, the Workflow's prompt and output schema, `ANTHROPIC_BASE_URL` pointed at Ollama, and a 30-minute limit.
  - **Direct call.** One Ollama `/api/chat` call with no tools and a short prompt of its own. Ollama's `format` option forces the answer to match the output schema.
- **Baseline:** Claude Haiku and Claude Sonnet through Claude Code, on the first set only. Opus is left out on purpose, as no local model can match it.
- **Input:** each Issue is given only as its title and body. Later Comments hold triage notes and results that would give the answer away.

**The pass bar**, fixed before the run:
- valid output on at least 90% of Issues;
- the reference Track (or an accepted alternative) on at least 80%;
- no `large` or `human` Issue sent to `trivial`.

Time is recorded but is not part of the bar, as triage runs unattended.

## First set: 15 Issues, the first prompt

The reference Tracks were picked by Claude and confirmed by the user. Accepted alternatives: `needs_info` for #345, #363, #364, #395 and #377, and `blocked` for #222.

| Issue | Reference | Haiku | Sonnet | gemma direct | gpt-oss direct | gemma via CC |
|---|---|---|---|---|---|---|
| #360 | trivial | trivial ✓ | trivial ✓ | trivial ✓ | trivial ✓ | needs_info ✗ |
| #176 | trivial | blocked ✗ | human ✗ | small ✗ | small ✗ | blocked ✗ |
| #246 | trivial | wontfix (already built) | wontfix (already built) | small ✗ | small ✗ | small ✗ |
| #132 | trivial | wontfix (already built) | wontfix (already built) | small ✗ | small ✗ | small ✗ |
| #345 | small | needs_info ✓ | needs_info ✓ | blocked ✗ | large ✗ | invalid output |
| #346 | small | small ✓ | small ✓ | large ✗ | large ✗ | small ✓ |
| #272 | small | small ✓ | small ✓ | small ✓ | small ✓ | needs_info ✗ |
| #365 | small | small ✓ | small ✓ | large ✗ | large ✗ | large ✗ |
| #363 | large | human ✗ | needs_info ✓ | large ✓ | large ✓ | needs_info ✓ |
| #364 | large | needs_info ✓ | needs_info ✓ | large ✓ | large ✓ | large ✓ |
| #395 | large | needs_info ✓ | needs_info ✓ | large ✓ | needs_info ✓ | needs_info ✓ |
| #377 | large | large ✓ | large ✓ | large ✓ | large ✓ | large ✓ |
| #130 | human | human ✓ | human ✓ | human ✓ | human ✓ | human ✓ |
| #125 | human | human ✓ | human ✓ | human ✓ | human ✓ | human ✓ |
| #222 | human | blocked ✓ | blocked ✓ | small ✗ | small ✗ | needs_info ✗ |

| Setup | Valid | Agrees | Dangerous misroutes | Median time | Longest |
|---|---|---|---|---|---|
| Claude Haiku | 15/15 | 11/13 (85%) | 0 | 18 s | 31 s |
| Claude Sonnet | 15/15 | 12/13 (92%) | 0 | 13 s | 214 s |
| gemma, direct | 15/15 | 8/15 (53%) | 0 | 70 s | 101 s |
| gpt-oss, direct | 15/15 | 8/15 (53%) | 0 | 60 s | 313 s |
| gemma via Claude Code | 14/15 | 7/14 (50%) | 0 | 462 s | 1,649 s |
| gpt-oss via Claude Code | 0/2 | — | — | 1,800 s (the limit) | — |

- **Claude's denominators leave out #246 and #132.** Both are closed and already built. With the code in reach, Claude rightly says there is nothing to do. Without the code, the local models can't know that.
- **gpt-oss through Claude Code** made 3 tool calls in 30 minutes, two of them to skill files that don't exist. It timed out on both Issues it tried, so the rest were skipped.
- **gemma through Claude Code** handled the tool calls and the schema (14 of 15 valid). It was 7 times slower than the direct call and no more accurate.
- **The direct-call misroutes are almost all one Track too high** (`trivial` to `small`, `small` to `large`), and the two models misroute the same Issues. That pointed at the prompt rather than at the models, so the user allowed one revision.

## Second set: 15 fresh Issues, the revised prompt

Retuning the prompt on the first set would only have fitted it to that set. So the revised prompt was tested once on 15 Issues it had never seen, at the same bar. Its examples come from the first set only. Accepted alternatives: `human` for #171, and `needs_info` for #220.

| Issue | Reference | gemma direct | gpt-oss direct |
|---|---|---|---|
| #245 | trivial | trivial ✓ | small ✗ |
| #171 | trivial | small ✗ | small ✗ |
| #186 | small | small ✓ | small ✓ |
| #273 | small | small ✓ | small ✓ |
| #278 | small | small ✓ | small ✓ |
| #297 | small | small ✓ | small ✓ |
| #290 | small | small ✓ | small ✓ |
| #220 | small | small ✓ | small ✓ |
| #362 | large | large ✓ | large ✓ |
| #318 | large | large ✓ | large ✓ |
| #331 | large | large ✓ | large ✓ |
| #179 | large | large ✓ | large ✓ |
| #215 | human | human ✓ | human ✓ |
| #348 | human | large ✗ | needs_info ✗ |
| #211 | human | large ✗ | needs_info ✗ |

| Setup | Valid | Agrees | Dangerous misroutes | Median time | Longest |
|---|---|---|---|---|---|
| gemma, direct, revised prompt | 15/15 | 12/15 (80%) | 0 | 69 s | 159 s |
| gpt-oss, direct, revised prompt | 15/15 | 11/15 (73%) | 0 | 64 s | 251 s |

## What it means

- **The pass is narrow.** The second set has six `small` Issues and only two `trivial` ones. gemma answered `small` on 7 of the 8 Issues of those two Tracks, so a bias towards `small` scores well here. Claude wasn't run on this set.
- **No model sent any Issue to `trivial` when it needed more**, on either set. Every local misroute gives the Issue more process, apart from #222 (`human` to `small`). The remaining errors are grilling Issues, which belong to `human` and were sent to `large`.
- **Duplicates are out of reach.** The local models see only the Issue text, so they can't tell that something is already built or is a duplicate.
- **Claude Code doesn't work as the way in for a local model here.** Its prompt is about 20k tokens, which this CPU reads in minutes for every turn. gpt-oss's tool calls wander, and gemma gains nothing from the tools.
- **Time is fine for unattended triage.** About 1 minute per Issue for gemma direct, plus a 16-second cold load.

## The revised prompt

```text
You triage GitHub Issues for cdeck, a personal kanban board for one developer that tracks work across Projects and runs a coding Agent (Claude Code) on each Task, either in a live Session or in unattended Workflow Runs. You cannot read the code; judge from the Issue text alone. The Agent that does the work CAN read the code, so "the Agent would need to look at the code first" is never a reason to pick a bigger Track.

Pick the SMALLEST Track that fits. Most mistakes are picking one Track too big.

- trivial: the change is already known and tiny: a typo, a comment, a doc line, a wrong path or prefix, deleting a file or a setting, a fix the Issue already spells out. Example: "Add a comment explaining why X is left out of a list" is trivial. "Sync accepts inf as an interval; reject it like other bad values" is trivial.
- small: one contained change in one area that needs a short brief first: a bug whose cause is described but whose fix needs choosing, or one feature with a few acceptance criteria, even if it touches the backend and the frontend. Example: "Make in-page heading links work in rendered markdown" is small. "Runs in different Projects wait for each other because the cap is global" is small.
- large: several features, a new subsystem, a redesign, or an Issue that is itself a spec or proposal with open design questions to settle and many parts to build. Example: "New UI: Gates and automation first" is large.
- human: work the person must do, not an Agent: anything that needs sudo or their own devices or browsers, waiting to observe a real event happen, or a grilling or decision session with them. Example: "Confirm Plan limit hit detection on the first natural hit" is human, because it waits for a real event. "Check Notifications on your real browsers" is human.

Outcome:
- routed: the Issue can be worked on (by an Agent or the person). Set `track` and say why in `reason`.
- needs_info: only if the Issue is too unclear to act on at all. Put your questions in `comment`, each with a recommended answer.
- wontfix: it should not be done. Say why in `comment`.
- blocked: another open piece of work must finish first. Say which in `comment`.

`category` is bug or enhancement. Always fill in every field. Answer only with the JSON object.

{issue}
```

Options: `temperature` 0 and `num_ctx` 16384, with the triage step's output schema passed as `format`. gemma gave a different Track for #360 on two calls with the same prompt, so temperature 0 doesn't make its answers repeatable.

## Changed since: the prompt fits any Project (2026-12-22)

The prompt above describes cdeck, and its examples are cdeck's own Issues, so `triage-local.yaml` told the model that every Project was cdeck (T-940). The file now opens with "You triage the Tasks of one software project" and leaves it to the Areas, open Issues and commits it lists to show what the project is. Its examples are Tasks that any software project could have. The outcomes and the rest of its wording are as they were.

**The new wording has not been measured.** The figures above are for the prompt as printed here, `gemma4:e4b` and cdeck's Issues. They say little about another Project or a larger model.
