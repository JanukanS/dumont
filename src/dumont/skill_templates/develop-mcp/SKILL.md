---
name: develop-mcp
description: Add, change or remove tools and prompts on the $server_name MCP server by editing its Python source files. Use when asked to give this server a new tool or prompt, fix or change one, or remove one.
---

# Developing the "$server_name" MCP server

"$server_name" is a [Dumont](https://github.com/JanukanS/dumont) server. Its tools and
prompts are plain Python functions in the folder:

    $source_dir

Dumont watches that folder. When a `.py` file in it is saved, added or deleted, the
server reloads its tools and prompts and tells the client that the lists changed. **Do not
restart the server**: edit the files and the change is live within a second.

## How tools and prompts are found

- Every `.py` file in the folder is imported, including files in sub-folders.
  Hidden folders (starting with `.`) and `__pycache__` are skipped.
- Every function **defined** in a file whose name starts with `tool_` becomes a tool,
  named without the prefix: `tool_add` becomes the tool `add`.
- Every function **defined** in a file whose name starts with `prompt_` becomes a
  prompt, named without the prefix: `prompt_review` becomes the prompt `review`.
- Every class **defined** in a file whose name ends with `Toolbox` is instantiated
  once, with no arguments, and its `tool_` and `prompt_` methods become tools and
  prompts in the same way.
- Functions and methods without either prefix are ordinary helpers and are not
  exposed.
- Functions a file imports from elsewhere are not exposed, even if their names start
  with `tool_` or `prompt_`.
- `async def` functions work too.

## Writing a tool

Type hints become the tool's input schema and the docstring becomes its description,
so give every parameter a type and every tool a docstring that says what it does and
when to use it:

```python
def tool_c_to_f(celsius: float) -> float:
    """Convert a temperature from Celsius to Fahrenheit."""
    return round(celsius * 9 / 5 + 32, 1)
```

- Parameters with defaults are optional in the schema.
- Use types that map to JSON: `str`, `int`, `float`, `bool`, `list[...]`, `dict[...]`,
  `Literal[...]`, Pydantic models and dataclasses.
- Return a value the client can read: a string, number, list, dict or Pydantic model.
- To fail, raise an exception with a clear message; the client receives it as a tool
  error.

## Writing a prompt

A prompt is a reusable message template that the client can offer its user, for
example as a slash command. Its parameters become the prompt's arguments and its
docstring becomes the prompt's description, so document what the prompt is for. It
returns the message text:

```python
def prompt_review(code: str, focus: str = "bugs") -> str:
    """Ask for a code review that concentrates on one concern."""
    return f"Review the following code, concentrating on {focus}:\n\n{code}"
```

- Parameters without defaults are required arguments; the rest are optional.
- Prompt arguments arrive as strings, so prefer `str` parameters.
- Return a string for a single user message. A list of strings sends several
  messages.

## Writing a toolbox

Use a toolbox when tools or prompts need to share state or setup, such as a cache, a
connection or a running list. All its methods share one instance:

```python
class NotesToolbox:
    def __init__(self):
        self.notes: list[str] = []

    def tool_add_note(self, text: str) -> int:
        """Save a note and return how many notes there are."""
        self.notes.append(text)
        return len(self.notes)

    def prompt_summarize_notes(self) -> str:
        """Ask for a summary of the saved notes."""
        return "Summarize these notes:\n" + "\n".join(self.notes)
```

- The class name must end with `Toolbox`, and `__init__` must take no arguments
  besides `self`. If `__init__` raises, the whole file counts as failed to load.
- `self` is not part of the tool's input schema or the prompt's arguments.
- Inherited, static and class methods with the prefixes count too.
- A tool or prompt name must still be unique across the whole server, toolboxes
  included.

## Changing tools and prompts

- **Add a tool**: define a new `tool_` function in an existing file, or create a new
  `.py` file in the folder.
- **Change a tool**: edit its function. The next call runs the new code.
- **Rename a tool**: rename the function; the old name disappears.
- **Remove a tool**: delete the function, rename it without the `tool_` prefix, or
  delete its file.
- Prompts work the same way with the `prompt_` prefix.

Group related tools in the same file and keep shared helpers in a module the others
import. The folder is on `sys.path`, so `import units` loads `units.py` from it.

## Rules and pitfalls

- Tool names must be unique, and so must prompt names; a tool and a prompt may share
  a name. If two files define the same tool or prompt, the first file in path order
  wins and the duplicate is ignored (and logged).
- If a file fails to import, for example because of a syntax error, its error is
  logged to the server's stderr and the tools and prompts it last loaded stay
  available. Check
  your edit: a broken file keeps serving its **old** code.
- Code at the top level of a file runs on every reload. Keep it cheap and free of
  side effects; do work inside the tool functions.
- Module-level state and toolbox instances are reset on every reload. Persist
  anything that must survive in a file or database.
- A function whose parameters cannot be turned into a schema is skipped and logged.

## Checking your change

After saving, list the server's tools or prompts again: the new or changed one should
appear with the description from its docstring. Then call the tool, or get the prompt,
with a typical input. If it is missing, look for an import error, a missing prefix, or
a duplicate name.
