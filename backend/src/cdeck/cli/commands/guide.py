"""`cdeck task guide`: how to use cdeck as the issue tracker, as a Markdown document."""

import argparse
from importlib import resources

from cdeck.cli.context import Context

NAME = "guide"
HELP = "Print how to use cdeck as the issue tracker. Needs no running cdeck and no Project."
# It touches neither a Project nor cdeck, so it takes neither --project nor --json.
TAKES_OPTIONS = False


def add_arguments(parser: argparse.ArgumentParser) -> None:
    pass


def run(ctx: Context, args: argparse.Namespace) -> None:
    text = resources.files("cdeck.cli").joinpath("guide.md").read_text(encoding="utf-8")
    ctx.stdout.write(text)
