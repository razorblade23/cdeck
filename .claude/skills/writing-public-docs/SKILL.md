---
name: writing-public-docs
description: How to write cdeck's public documentation in website/, for people rather than Agents. Use when writing or changing any page there. Not for docs/, ADRs, the Glossary or text in the app.
---

# Writing the public docs

Write as if you were explaining cdeck to another developer at your desk: specific, direct and brief. They run coding Agents already. They don't know cdeck's words yet.

Adapted from [`human-writing`](https://github.com/pr-pm/prpm/blob/main/.claude/skills/human-writing/SKILL.md) by PRPM (MIT, see `LICENSE` beside this file).

## Facts first

- Check every statement against `docs/`, `GLOSSARY.md` or the code before you write it. If they disagree, the code is right: say so in your report.
- Invent nothing: no user counts, timings, quotes, benchmarks or "many developers find". A number is one you can point at, such as a default or a limit.
- Say what doesn't work, and when. "Codex can't do this" helps more than silence.
- Explain the idea and the common use. An edge case belongs in `docs/`; link to it on GitHub if a reader may hit it.

## Words

- Use the Glossary's terms, capitalised as it does (a Task, a Run, a Gate), and none of the words it says to avoid. Pages in the app use the same ones.
- Explain a term the first time a page uses it, in half a sentence, or link it to its page. Don't paste the Glossary's definition: it is written to be exact, not to teach.
- Name buttons and fields exactly as the app shows them, in bold.
- cdeck is lowercase, also at the start of a sentence.
- No ADR numbers, Task numbers or source paths of cdeck in the text.

## Sentences

- Open with the information. Not "In this page we will look at", but "A Gate stops the Run and asks you a question."
- Say "you", use the active voice and the present tense.
- Short sentences, one idea each. If you wouldn't say it aloud, rewrite it.
- Drop hedges ("might potentially"), fillers ("very", "simply", "just") and announcements ("let's dive in", "it's worth noting").
- No sales words: seamless, powerful, effortless, unlock, supercharge, robust.
- No contrast for effect: "It's not just a board, it's..." says nothing. Say what it is.
- Don't group in threes by habit, and don't end a paragraph by restating it.
- Few dashes. A full stop or a comma usually does it.
- No exclamation marks and no emoji.

## Pages

- One page answers one question. Its first paragraph gives the short answer.
- Headings say something: "When the Agent asks you something", not "Asking overview".
- Show, then explain: a picture, a Workflow file or a command before the paragraph about it.
- Every example runs. A Workflow in a page is a valid file or a valid Step, and uses the Pantry sample Project.
- A list is for things that are parallel. An explanation is prose.
- End with where to go next, never with a summary. A Step page ends with its field tables instead, and links other Steps where it speaks of them.
- Each picture has alt text that says what to see in it.

## A Step page

In this order, each short:

1. What it does, in one or two sentences.
2. The smallest useful example, as YAML.
3. When to use it, and which other Step to use when it doesn't fit.
4. What it needs before it can run: Project switches, earlier Steps, a Worktree, a Linked Task.
5. What happens while it runs, and what you see on the Run page.
6. How it can end, and what the Run does then.
7. What it passes on, and how a later Step reads it.
8. A worked example that connects it to other Steps.
9. The generated table of its fields, which is for looking things up and ends the page.

Leave out what has nothing to say: a Step that is over at once needs no part about its running.

## Before you finish

If the skill [`humanizer`](https://github.com/blader/humanizer) is installed (`~/.claude/skills/humanizer/SKILL.md`), apply it to the passages you changed, or to the whole page if it is new.
It may add facts of its own: don't let it. Where it disagrees with this skill or the Glossary, they win.

Then read the page from the top as someone who has never seen cdeck. Then:

- Could a sentence stand on any other product's site? Make it about cdeck, or cut it.
- Is every claim checked?
- What can go? The second draft is shorter than the first.
