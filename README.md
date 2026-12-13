# Dumont: The Prototyping MCP Server

Dumont turns a folder of Python files into an [MCP](https://modelcontextprotocol.io) server.
Every function whose name starts with `tool_` in any `.py` file in the folder becomes a
tool, and every one that starts with `prompt_` becomes a prompt, named without the
prefix (`tool_hello` becomes the tool `hello`). Edit, add or delete files while the
server runs and the tools and prompts update immediately: connected clients are told
that the lists changed.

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

## Quick start with Claude Code

1. Install Dumont and create a server folder with a hello-world tool:

   ```sh
   uv tool install git+https://github.com/JanukanS/dumont
   dumont init greeter
   ```

   This creates `greeter/hello.py`:

   ```python
   def tool_hello(name: str = "world") -> str:
       """Say hello to someone."""
       return f"Hello, {name}!"
   ```

2. Register it with Claude Code. Use an absolute path, since Claude Code may start
   the server from a different directory:

   ```sh
   claude mcp add greeter -- dumont "$PWD/greeter"
   ```

3. Start `claude` and check that the server is connected with `/mcp`. Then ask:

   > Use the hello tool to greet Ada.

   Claude calls `hello` and gets back `Hello, Ada!`.

4. Leave Claude Code running and add a tool by editing `greeter/hello.py`:

   ```python
   def tool_shout(text: str) -> str:
       """Return the text in upper case."""
       return text.upper()
   ```

   Save the file. Dumont reloads and tells Claude Code that the tool list changed,
   so you can ask straight away:

   > Use the shout tool on "dumont works".

To remove the server later, run `claude mcp remove greeter`.

## Use

```sh
dumont init <servername>   # create <servername>/ with a hello-world tool
dumont <servername>        # serve it (short for `dumont run <servername>`)
```

`<servername>` is both the server's name and the folder holding its code. Put any
number of Python files in the folder:

```
weather/
├── forecast.py
└── units.py
```

```python
# weather/units.py
def tool_c_to_f(celsius: float) -> float:   # the tool "c_to_f"
    """Convert Celsius to Fahrenheit."""
    return round_1(celsius * 9 / 5 + 32)

def round_1(x: float) -> float:              # no tool_ prefix: not a tool
    return round(x, 1)
```

Functions starting with `prompt_` become prompts: reusable message templates a client
can offer its user, for example as a slash command. The prompt's arguments come from
the function's parameters, its description is the function's docstring, and the
function returns the message text:

```python
# weather/prompts.py
def prompt_trip_weather(city: str, days: int = 3) -> str:   # the prompt "trip_weather"
    """Plan clothing for a trip from the forecast."""
    return f"Check the {days}-day forecast for {city} and suggest what to pack."
```

Tools and prompts that share state can live in a toolbox: a class whose name ends with
`Toolbox`. Dumont creates one instance of each toolbox class, with no arguments, and its
`tool_` and `prompt_` methods become tools and prompts just like functions do. All the
methods use the same instance, so they can share data through `self`:

```python
# weather/favourites.py
class FavouritesToolbox:
    def __init__(self):
        self.cities: list[str] = []

    def tool_add_city(self, city: str) -> list[str]:   # the tool "add_city"
        """Add a city to the favourites."""
        self.cities.append(city)
        return self.cities

    def prompt_compare(self) -> str:                   # the prompt "compare"
        """Compare the weather in the favourite cities."""
        return f"Compare today's weather in {', '.join(self.cities)}."
```

The server speaks MCP over stdio, so any MCP client can launch it as a command.

Notes:

- Type hints and docstrings become each tool's input schema and description, and each
  prompt's arguments and description.
- A tool and a prompt may share a name (`tool_review` and `prompt_review`); two tools,
  or two prompts, may not.
- Only functions and toolbox classes *defined* in a file are used; names it imports are
  not.
- A toolbox's inherited, static and class methods count too. A toolbox is re-created
  on every reload, so its state starts over whenever a file changes. If creating it
  raises an error, its file counts as failed to load (see below).
- Sub-folders are scanned too; hidden folders and `__pycache__` are skipped.
- Files can import each other (`import units`), since the folder is on `sys.path`.
- If a file fails to import (say, mid-edit with a syntax error), the error is logged to
  stderr and that file's previous tools and prompts stay available until it loads again.
- If two files define the same tool or prompt, the first file in path order wins and the
  duplicate is logged.
- To serve a folder that is itself named `init` or `run`, use `dumont run init`.

## The `develop-mcp` skill

Every Dumont server also serves an [Agent Skill](https://agentskills.io) named
`develop-mcp`. It tells an agent how to change the server: where its source folder is,
how `tool_` and `prompt_` functions become tools and prompts, and the pitfalls of editing while the server runs.
With it, you can ask the agent connected to the server to add or change a tool or prompt, and it
can edit the folder itself.

The skill is served with the draft MCP
[skills extension](https://modelcontextprotocol.io/extensions/skills/overview)
(`io.modelcontextprotocol/skills`, SEP-2640):

- Its text is the resource `skill://develop-mcp/SKILL.md`, filled in with the server's
  name and folder. Any client that supports resources can list and read it.
- Clients that support the extension also find it through `skills/list` and
  `skills/get`.

To serve the tools without the skill, for example once the server is finished, set
the environment variable `DUMONT_DEV=0`:

```sh
DUMONT_DEV=0 dumont greeter
```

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

### Test environment

To try your changes the way a user would, outside this repo, create a separate test
environment with [just](https://just.systems):

```sh
just dev_setup ../dumont-test            # install dumont from the main branch
just dev_setup ../dumont-test my-branch  # or from another local branch
```

`dev_setup DIRECTORY [BRANCH]` creates `DIRECTORY` if needed, which must be outside
this repository. It runs `uv init --bare` there and installs dumont from `BRANCH`
(default `main`) of your local clone. Then it copies in `dev/dev_justfile` as that
environment's `justfile`. Dumont is installed through git, so only committed changes
reach the test environment.

Inside the test environment:

```sh
just init greeter   # create greeter/ and add it to this folder's mcp.json
just claude         # start Claude Code with the servers in mcp.json
just update         # pull the latest commits of the branch, after you commit
```

`just init` records each server in `mcp.json` with absolute paths. `just claude` runs
`claude --mcp-config mcp.json`, so the servers load for that session only and nothing
is added to your Claude Code configuration. Any extra arguments are passed on to
`claude`, for example `just claude --strict-mcp-config` to load only these servers.

### Documentation

The documentation site in `docs/` is generated by [pdoc](https://pdoc.dev) from the
docstrings and this README. Regenerate it after changing either:

```sh
just gen_docs        # or: uv run pdoc dumont -o docs
```
