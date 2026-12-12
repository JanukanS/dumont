"""Command-line interface.

    dumont <servername>        serve the folder <servername> (same as `dumont run`)
    dumont run <servername>    serve the folder <servername>
    dumont init <servername>   create <servername>/ with a hello-world tool
"""

from __future__ import annotations

import sys
from pathlib import Path

import click

HELLO_TEMPLATE = '''\
"""Tools for the {name} MCP server.

Every function here whose name starts with "tool_" is a tool, named without
the prefix: tool_hello becomes the tool "hello". Edit this file while
`dumont {name}` is running and the tools update immediately.
"""


def tool_hello(name: str = "world") -> str:
    """Say hello to someone."""
    return f"Hello, {{name}}!"
'''


class DefaultRunGroup(click.Group):
    """A group where `dumont <servername>` means `dumont run <servername>`."""

    def parse_args(self, ctx: click.Context, args: list[str]) -> list[str]:
        if args and not args[0].startswith("-") and args[0] not in self.commands:
            args = ["run", *args]
        return super().parse_args(ctx, args)


@click.group(cls=DefaultRunGroup)
@click.version_option(package_name="dumont")
def main() -> None:
    """Prototype MCP servers whose tools reload as you edit their source.

    `dumont <servername>` serves the folder <servername>; it is short for
    `dumont run <servername>`.
    """


@main.command()
@click.argument("servername", type=click.Path(file_okay=False, path_type=Path))
def run(servername: Path) -> None:
    """Serve the folder SERVERNAME as an MCP server over stdio.

    Every function named tool_* in its Python files becomes a tool, and the tools
    reload whenever a file changes.
    """
    if not servername.is_dir():
        raise click.UsageError(
            f"folder not found: {servername} (create one with `dumont init {servername}`)"
        )
    from dumont.server import Dumont  # deferred: keeps `--help` and `init` fast

    # Sibling modules imported by the source files are re-imported on every
    # reload; skip bytecode caches so a fast edit is never served stale.
    sys.dont_write_bytecode = True
    Dumont(servername, name=servername.resolve().name).run("stdio")


@main.command()
@click.argument("servername", type=click.Path(file_okay=False, path_type=Path))
def init(servername: Path) -> None:
    """Create the folder SERVERNAME with a hello-world tool."""
    hello = servername / "hello.py"
    if hello.exists():
        raise click.ClickException(f"{hello} already exists")
    servername.mkdir(parents=True, exist_ok=True)
    name = servername.resolve().name
    hello.write_text(HELLO_TEMPLATE.format(name=name))
    click.echo(f"Created {hello}")
    click.echo(f"Run it with:  dumont {servername}")
    click.echo(f"Add it to Claude Code with:  claude mcp add {name} -- dumont {servername.resolve()}")


if __name__ == "__main__":
    main()
