# The public docs are written apart from docs/

Status: accepted (T-1047).

`docs/` says exactly how cdeck behaves, edge cases included, and is read mostly by Agents. It is too detailed to learn cdeck from. So the pages for people are written fresh in `website/`, a static site published on GitHub Pages, and `docs/` stays where it is, for Agents and contributors.

Two texts about one thing drift apart. Three rules hold them together:

- **The public pages explain the idea and the common use**, and leave edge cases to `docs/`. Most changes then don't touch them.
- **A change that a user would notice updates its public page in the same Pull request.**
- **What can be generated is.** The table of a Step kind's fields comes from `backend/src/cdeck/workflows/schema.json`, and images and videos are made by a script from sample data. No picture shows a real Project.

The site always describes `main`, as cdeck is installed from the repository.

## Considered Options

- **Publishing `docs/` as it is**: nothing to keep in step, but newcomers would get about 110,000 words written for Agents.
- **Moving everything into `docs/for-humans/` and `docs/for-agents/`**: the same split, but it breaks the paths that code, tests, prompts and `CLAUDE.md` name, and conflicts with every branch in progress.
- **Rewriting `docs/` for both readers**: an Agent needs every edge case, and a person learning cdeck needs them left out.
- **Making the images at each publish**: always current, but slow, and a failed screenshot would hold up the correction of a word. They are committed, and remade with one command.

## Consequences

- A reviewer has to ask whether a change is one a user would notice. Nothing checks it.
- Images go out of date silently until someone runs the command.
