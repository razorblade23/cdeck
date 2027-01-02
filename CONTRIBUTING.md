# Contributing

Thanks for looking. cdeck is built by one person for their own way of working, so it stays small on purpose: [what it is not](README.md#what-it-is-not) is as much a part of it as what it does. Ask in an Issue before starting on a big change, so neither of us wastes the work.

## Issues

Bugs and ideas are welcome as [GitHub Issues](https://github.com/razorblade23/cdeck/issues). They are an intake: the work itself is tracked as Tasks in cdeck ([issue tracker](docs/agents/issue-tracker.md)). A security problem goes to [`SECURITY.md`](SECURITY.md), not an Issue.

## Getting set up

[Development](README.md#development) in the README has the commands. In short: `make install`, then `make dev-backend` and `make dev-frontend` in two terminals.

## Before a Pull request

- Read [`CODING_STANDARDS.md`](CODING_STANDARDS.md): it is what a review checks.
- For anything in the interface, read [`docs/ui-patterns.md`](docs/ui-patterns.md) and [`DESIGN.md`](DESIGN.md) first.
- A change in behaviour updates the topic file under [`docs/`](docs/README.md); the README changes only when features, setup or commands do. Terms are in [`GLOSSARY.md`](GLOSSARY.md), decisions in [`docs/adr/`](docs/adr/). The public docs, for people, are written apart from `docs/`, in [`website/`](website/); update a page there when the change makes it wrong.
- Run `make lint` and `make test-full`. CI runs the lint and format checks, the [Python type check](docs/testing.md#type-check), the frontend's tests and build, the [generated API types](docs/testing.md#generated-api-types), the [browser tests](docs/testing.md#browser-tests), and the backend's fast and heavy tests, but it skips the tests that need a real Sandbox: only your own full run covers those ([what a green Pull request does not cover](docs/testing.md#what-a-green-pull-request-does-not-cover)).
- Give the Pull request a title that reads well on its own: it becomes its line in the [`CHANGELOG`](CHANGELOG.md) when it is merged. Label it `skip-changelog` to leave it out. An ADR or spec goes in the same Pull request as the feature it is for ([big work](docs/agents/big-work.md)).

By contributing you agree that your contribution is licensed under the [MIT License](LICENSE).
