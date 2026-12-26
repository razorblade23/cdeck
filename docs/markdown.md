# Markdown

cdeck renders GitHub-flavoured markdown wherever you read text written in it. The browser renders it, not GitHub ([ADR-0025](adr/0025-markdown-renders-in-the-browser.md)), so it works the same for Linked and Local Tasks and needs no network.

## Where it is rendered

- **Task body**, in the Task panel and under **Show details** in the [Focus view](focus-view.md#focus-view). A Linked Task's body is read-only. A Local Task's body shows rendered; **Edit**, beside the title in the panel, swaps in the title and the markdown text, with **Save** and **Cancel**. The panel shows the first lines of a long body, with [**Show all**](board.md#the-task-panel), measured as rendered, so a diagram counts at the height it is drawn.
- **[Comments](comments.md)** of a Linked Task's Issue, and **[Notes](comments.md#notes)** on any Task.
- **A Gate's message** on the [Run page](workflows/using.md#gates-and-answers), with nothing left out, as you read it before an Answer. Raw HTML, comments and `<details>` included, shows as written. A link shows its address after its text where the two differ, and its title. A link reference definition, an image and a footnote with its mark show as written. A list keeps the numbers written, a table shows every cell, a `mermaid` block stays code, a fence's info string shows above it, and code wraps. A character that shows nothing or turns the text around it shows as its code, such as `‹U+202E›`. Where Markdown uses up characters of the message, as the stars in `src/*.ts and lib/*`, a fold under it, **As written**, has the message unrendered. The texts cdeck writes in place of a message, at the Gate for a Track change and the one after an Agent resolved Conflicts, are plain text, and so is the message in a Notification.
- **[Handoff notes](handoff-notes.md)** in the Task panel and the Focus view. A Card's two-line preview shows the note as plain text, with the markdown markers dropped.

Ideas in the Inbox stay plain text.

## Where it is not

Where you approve Issue text for an Agent, cdeck shows it exactly as written, unrendered: the **text you approve** on the [Dispatch](workflows/using.md#dispatch) sheet, and the list of Tasks at a Gate that a Delegate step names. Rendering could hide text you are approving, such as an HTML comment, a collapsed `<details>` or a link whose label is not its URL. A Gate's message is rendered all the same: an Agent's plan is hard to read as raw markdown, and there the renderer is told to leave nothing out ([above](#where-it-is-rendered)).

## What it supports

- Headings, emphasis, lists, quotes, code and code blocks, rules and links, as in plain markdown.
- GitHub's extensions: tables, strikethrough, footnotes, URLs turned into links, and task lists, whose checkboxes are shown but can't be ticked.
- A safe subset of HTML, as on GitHub, such as `<details>` and `<summary>`, `<kbd>`, `<sub>`, `<sup>` and `<br>`. Scripts, styles, iframes, forms and event handlers are always removed, whoever wrote the text.

A single line break is kept, as GitHub does in Issues and Comments.

Links open in a new tab. A relative link in an Issue's body or its Comments, such as `/owner/repo/blob/main/x.md` or `../pull/3`, goes where it would on the Issue's page on GitHub. Elsewhere, in a Local Task's body or a Handoff note, there is no page to go from, so a relative link shows as plain text.

In-page links scroll to their target: footnotes, links to headings, such as a table of contents, and links to a raw HTML `id` or `<a name="…">` anchor. A heading is linked to as on GitHub: `## Getting started` is `#getting-started`, and a second heading of the same name is `#getting-started-1`. A link reaches only targets in the same text, so one in a Comment can't point at a heading in the Task's body. Following one doesn't change the address or add to the browser's history.

**Images are never loaded.** Each shows as a link labelled with its alt text, or its address if it has none. That way, someone who files an Issue on a public repo can't tell when you read it. Images attached to an Issue in a private repo need a GitHub login, so they couldn't load anyway. Open the link, or the Issue on GitHub, to see them.

Fenced code blocks in common languages, such as TypeScript, Python, shell, JSON and SQL, are syntax highlighted by the name after the opening fence; a block with no language, or another one, shows as plain text. `#123`, `owner/repo#123` and `@user` become links to GitHub, as on GitHub: `#123` to that issue in the Project's GitHub repo (GitHub redirects it to the Pull request when the number is one), `@user` to `https://github.com/user`. They are linked on every surface, for Linked and Local Tasks alike, and open in a new tab. In a Project with no GitHub repo none of them is linked. Nothing inside code, an existing link or an email address is linked, and `#123` does not open a Task in cdeck: `T-42` does, below.

## Task numbers

`T-42` opens the Task with [number](board.md#task-numbers) 42 of the Project the text belongs to, as each Project counts its own numbers: that Project's board with its panel open, from any page. It looks like a link and its tooltip is the Task's title. A number that Project has no Task with stays plain text, even if another Project has one, and so does one inside code or a link, or glued to a word or a path (`NOT-42`, `a/T-42`). It is read the same way on every surface that renders markdown, for Linked and Local Tasks alike. See [ADR-0025](adr/0025-markdown-renders-in-the-browser.md#addendum-t-42-task-numbers).

A fenced `mermaid` block shows as a diagram, in Mermaid's dark theme. Mermaid is loaded the first time a page has a diagram, from cdeck itself, not the network; until it is, the block shows as code. A diagram that Mermaid can't parse or draw stays as that code block, with no error message. A diagram wider than the column scrolls within its own box. Diagrams are drawn under Mermaid's `strict` security level, whatever the diagram's own `%%{init}%%` says: `click` links and callbacks do nothing, and labels can't hold scripts or load anything. A Card's preview shows a diagram's source as plain text.
