"""`cdeck project show`: a Project's Kinds, Areas and Tracks. With `--json`, in the form that
`cdeck project draft` takes.
"""

import argparse
from typing import Any

from cdeck.cli.context import Context
from cdeck.cli.projects import resolve_project

NAME = "show"
HELP = "Show the Project's Kinds, Areas and Tracks, in order."


def add_arguments(parser: argparse.ArgumentParser) -> None:
    pass


def run(ctx: Context, args: argparse.Namespace) -> None:
    project = resolve_project(ctx, args.project)
    if args.json:
        ctx.say_json(
            {
                "version": project["lists_version"],
                "kinds": project["kinds"],
                "areas": project["areas"],
                "tracks": project["tracks"],
            }
        )
        return
    lines = [f"Project {project['name']} (version {project['lists_version']})", "", "Kinds:"]
    lines += [
        f"  {k['name']}{' (built in)' if k['built_in'] else ''}: {k['description']}"
        for k in project["kinds"]
    ]
    lines += ["", "Areas:"]
    lines += [f"  {a['name']}: {a['description']}" for a in project["areas"]] or ["  none"]
    lines += ["", "Tracks (the first that matches a Task's Assessment is its Track):"]
    lines += [
        f"  {track['name']}: {_condition(track)} -> {track['workflow'] or '(none picked)'}"
        + _priority(track)
        + (", starts when taken on" if track["start_when_taken_on"] else "")
        + (", may merge without you" if track["merge_without_you"] else "")
        for track in project["tracks"]
    ]
    lines += never_match_lines(project["tracks"], project["tracks_never_match"])
    ctx.say("\n".join(lines))


def _priority(track: dict[str, Any]) -> str:
    level = track["priority"]  # None for the fixed first Track
    return "" if level in (None, "normal") else f", Priority {level.capitalize()}"


def never_match_lines(tracks: list[dict], found: list[dict[str, Any]]) -> list[str]:
    return [
        f"Warning: the Track {tracks[n['place']]['name']} can never match: "
        f"{tracks[n['caught_by']]['name']}, above it, catches all it would."
        for n in found
    ]


def _condition(track: dict[str, Any]) -> str:
    parts = [
        f"{label} is {' or '.join(track[name])}"
        for name, label in (("kinds", "Kind"), ("efforts", "Effort"), ("areas", "Area"))
        if track[name] is not None
    ]
    return ", ".join(parts) or "everything else"
