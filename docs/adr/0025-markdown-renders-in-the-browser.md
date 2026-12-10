# Markdown renders in the browser, not by GitHub

Status: accepted.

Task bodies, Comments and Handoff notes are written in GitHub-flavoured markdown, and cdeck shows them rendered. The browser renders them, from the raw text cdeck already stores or reads, with one sanitizing GFM renderer for every surface. cdeck doesn't ask GitHub for its rendered HTML (`body_html`) and doesn't call GitHub's `/markdown` API.

Rendering is only for reading. Where you approve Issue text for an Agent (the Dispatch sheet and the delegation list at a Gate), cdeck keeps showing the exact raw text, because rendering can hide text: an HTML comment, a collapsed `<details>`, a link whose label is not its URL.

## Considered Options

- **GitHub's `body_html` for Linked Tasks and Comments**: exactly GitHub's output, with `#123` and `@user` links and proxied images, for free. But Local Tasks and Handoff notes never touch GitHub, so they would need a second renderer, or a network call for text that is purely local. Two renderers would disagree on the same markdown, and Sync and the API would have to carry HTML as well as text.
- **GitHub's `/markdown` API for everything**: one renderer that matches GitHub, but every view of a body becomes a GitHub call, which fails offline and counts against the rate limit.
- **No rendering**: safe and simple, but issue bodies and the Agent's notes are hard to read as raw markdown.

## Consequences

- What cdeck shows can differ from GitHub in small ways. GitHub-only features (`#123` and `@user` links, Mermaid, syntax highlighting) are cdeck's to add, each on its own.
- Sanitizing is cdeck's job. Anyone who can file an Issue on a public repo writes text that cdeck renders, so scripts, styles, iframes, forms and event handlers are always stripped, and only a GitHub-like subset of HTML is kept.
- Images never load. GitHub's image proxy isn't there, a remote image would let anyone see when you read an Issue, and private-repo attachments need a GitHub login that the browser doesn't have. Images show as links, which you can open on GitHub.
- Sync, the API and storage stay as they are: raw text only.
