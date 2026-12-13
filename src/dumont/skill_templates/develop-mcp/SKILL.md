---
name: develop-mcp
description: Add, change or remove tools on the $server_name MCP server by editing its Python source files. Use when asked to give this server a new tool, fix or change one of its tools, or remove one.
---

# Developing the "$server_name" MCP server

"$server_name" is a [Dumont](https://github.com/JanukanS/dumont) server. Its tools are
plain Python functions in the folder:

    $source_dir

Dumont watches that folder. When a `.py` file in it is saved, added or deleted, the
server reloads its tools and tells the client that the tool list changed. **Do not
restart the server**: edit the files and the change is live within a second.

## How tools are found

- Every `.py` file in the folder is imported, including files in sub-folders.
  Hidden folders (starting with `.`) and `__pycache__` are skipped.
- Every function **defined** in a file whose name starts with `tool_` becomes a tool,
  named without the prefix: `tool_add` becomes the tool `add`.
- Functions without the prefix are ordinary helpers and are not exposed.
- Functions a file imports from elsewhere are not tools, even if their names start
  with `tool_`.
- `async def` functions work as tools too.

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

## Changing tools

- **Add a tool**: define a new `tool_` function in an existing file, or create a new
  `.py` file in the folder.
- **Change a tool**: edit its function. The next call runs the new code.
- **Rename a tool**: rename the function; the old name disappears.
- **Remove a tool**: delete the function, rename it without the `tool_` prefix, or
  delete its file.

Group related tools in the same file and keep shared helpers in a module the others
import. The folder is on `sys.path`, so `import units` loads `units.py` from it.

## Rules and pitfalls

- Tool names must be unique. If two files define the same tool, the first file in
  path order wins and the duplicate is ignored (and logged).
- If a file fails to import, for example because of a syntax error, its error is
  logged to the server's stderr and the tools it last loaded stay available. Check
  your edit: a broken file keeps serving its **old** code.
- Code at the top level of a file runs on every reload. Keep it cheap and free of
  side effects; do work inside the tool functions.
- Module-level state is reset on every reload. Persist anything that must survive in
  a file or database.
- A function whose parameters cannot be turned into a schema is skipped and logged.

## Checking your change

After saving, list the server's tools again: the new or changed tool should appear
with the description from its docstring. Then call it with a typical input. If it is
missing, look for an import error, a missing `tool_` prefix, or a duplicate name.
