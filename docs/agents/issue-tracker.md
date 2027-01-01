# Issue tracker: cdeck

Issues and specs live in cdeck as Tasks. Run `cdeck task guide` for how to do each operation: it has
the sections "When a skill says 'publish to the issue tracker'", "fetch the relevant ticket" and
"Wayfinding operations", and the commands under Conventions.

GitHub Issues are only an intake: Sync brings them in as Linked Tasks in Intake, as a Task you create lands there too, until the user takes it on (see **Intake** in the guide). Don't create, label or close Issues with `gh`. Pull requests stay on GitHub and use `gh` as before.

The tickets of a `/wayfinder` map, and the Child Tasks of a spec, collect their work on one shared branch, and open no Pull request to `main` of their own: see [One Pull request for a big piece of work](big-work.md). Write the branch's name in the map's **Notes** when you chart it.
