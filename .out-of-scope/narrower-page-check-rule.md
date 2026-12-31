# A narrower rule for when a server change gets a Page check

The review prompts of the shipped `trivial`, `small` and `breakdown` keep one rule for `page_check`: it is needed if the work changes what a user sees or can do on a page, and when the reviewer is unsure. They do not add that a change on the server counts only where it shows, hides or enables something, and not where it changes just the words or the data an unchanged page shows.

## Why this is out of scope

**The two mistakes don't cost the same.** A Page check that wasn't needed costs about a dollar and some minutes. One that is wrongly left out means that nobody looks at the page (ADR-0074). A narrower rule trades the first for the second.

**Words and data can break a page whose code didn't change.** A longer message or an unusual value can cut off or hide what the user needs. ADR-0074 turned down choosing by file patterns partly because that misses a change elsewhere that alters a page's text.

**The Runs don't show a problem.** By 2026-12-31, 14 Runs had made this decision, five of them for a change with no frontend code. None said `not_needed` where that was clearly wrong; one was debatable, as only the error message on a page changed. One or two were cautious: the dearest took 11.5 minutes and $1.15. The case that prompted the request, T-1185, was judged rightly: the page already hid the Accept button before that change.

## When to look at it again

- A `not_needed` lets a real fault on a page through.
- Checks that nobody needed become common, not one or two in 14 Runs.

## Prior requests

- T-1189: "The review judges unevenly whether a server change needs a Page check"
