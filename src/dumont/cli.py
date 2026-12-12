"""Command-line entry point: ``dumont <servername>``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dumont.server import Dumont


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="dumont",
        description=(
            "Run an MCP server over stdio whose tools are the public functions in "
            "the Python files of the folder <servername>. Tools reload when files change."
        ),
    )
    parser.add_argument(
        "servername",
        help="name of the MCP server and of the folder holding its source code",
    )
    args = parser.parse_args(argv)

    source_dir = Path(args.servername)
    if not source_dir.is_dir():
        parser.error(f"folder not found: {source_dir}")
    # Sibling modules imported by the source files are re-imported on every
    # reload; skip bytecode caches so a fast edit is never served stale.
    sys.dont_write_bytecode = True
    Dumont(source_dir, name=source_dir.resolve().name).run("stdio")


if __name__ == "__main__":
    main()
