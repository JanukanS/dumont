# Dumont: The Prototyping MCP Server

Dumont turns a folder of Python files into an [MCP](https://modelcontextprotocol.io) server.
Every public function (one whose name does not start with `_`) defined in any `.py` file
in the folder becomes a tool. Edit, add or delete files while the server runs and the
tools update immediately: connected clients are told that the tool list changed.

## Install

Dumont needs Python 3.14 and is installed from GitHub with [uv](https://docs.astral.sh/uv/).

As a command-line tool:

```sh
uv tool install git+https://github.com/JanukanS/dumont
```

As a library in a uv project:

```sh
uv add git+https://github.com/JanukanS/dumont
```

To try it without installing:

```sh
uvx --from git+https://github.com/JanukanS/dumont dumont <servername>
```

## Use

Create a folder named after your server and put Python files in it:

```
weather/
├── forecast.py
└── units.py
```

```python
# weather/units.py
def c_to_f(celsius: float) -> float:
    """Convert Celsius to Fahrenheit."""
    return celsius * 9 / 5 + 32

def _round(x):  # leading underscore: not a tool
    return round(x, 1)
```

Run it:

```sh
dumont weather
```

`weather` is both the server's name and the folder holding its code. The server speaks
MCP over stdio, so register it with your MCP client as a command. For Claude Code:

```sh
claude mcp add weather -- dumont /absolute/path/to/weather
```

Notes:

- Type hints and docstrings become each tool's input schema and description.
- Only functions *defined* in a file become tools; names it imports do not.
- Sub-folders are scanned too; hidden folders and `__pycache__` are skipped.
- Files can import each other (`import units`), since the folder is on `sys.path`.
- If a file fails to import (say, mid-edit with a syntax error), the error is logged to
  stderr and that file's previous tools stay available until it loads again.
- If two files define a function with the same name, the first file in path order wins
  and the duplicate is logged.

## Use as a library

```python
from dumont import Dumont

server = Dumont("weather")        # name defaults to the folder name
server.run("stdio")               # serves and hot-reloads
```

`Dumont` is a subclass of the MCP SDK's `MCPServer`, so you can also add tools,
resources and prompts to it in code. `server.reload()` rescans the folder by hand.

## Develop

```sh
uv sync
uv run pytest
```
