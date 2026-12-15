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

## Addendum: Mermaid diagrams

A fenced `mermaid` block is drawn by Mermaid, loaded on first use from a chunk of its own that cdeck serves. Mermaid is initialized once, with `securityLevel: 'strict'`, and a diagram's `%%{init}%%` can't change that. `strict` sanitizes labels with DOMPurify and turns `click` links and callbacks off. cdeck doesn't call Mermaid's `bindFunctions` or register icon packs, so a diagram links nowhere and loads nothing, as images don't.

The SVG that Mermaid returns is put into the page as it is. It doesn't go through the markdown sanitizer, which would strip the SVG and its styles. It is trusted because it comes from cdeck's own Mermaid call under `strict`, not from the author's HTML. The block's source does go through the sanitizer first, as every code block does.

Mermaid's `sandbox` level is not used. It puts each diagram in an iframe, and iframes are always removed. A diagram Mermaid can't parse or draw stays as its code block, rather than as Mermaid's error diagram.

## Addendum: `#123` and `@user` references

`#123`, `owner/repo#123` and `@user` become links to GitHub, as on GitHub: `#123` to `https://github.com/<owner>/<repo>/issues/123` (GitHub redirects it to the Pull request when the number is one), `@user` to `https://github.com/user`. A bare `#123` resolves against the Project's GitHub repo, not only a Linked Task's Issue, so that Handoff notes and Local Task bodies get links too. In a Project with no GitHub repo, none of them is linked, as relative links are not without a base.

`#123` does not open its Task in cdeck. The renderer would need the board's data and a route to a Task panel, which cdeck doesn't have, and an Issue that is closed or Dismissed has no Task on the board, so the same text would link to two kinds of place. That can be added on its own later.

Nothing inside code, an existing link or an email address is linked.

## Addendum: `T-42` task numbers

`T-42` is a Task's number (ADR-0036), and it does open its Task in cdeck, which `#123` does not: the number is cdeck's own, never given to another Task, so one text means one Task. The renderer marks each `T-42` outside code, `<pre>` and links as a link of its own scheme, after the sanitizer, so that nothing an author writes can make one. The component that draws it asks the API for the Task, and shows a link only if it exists. A number of no Task is plain text, which also holds while the answer is awaited.
