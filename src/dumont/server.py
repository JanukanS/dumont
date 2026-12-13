"""Hot-reloading MCP server built from a folder of Python source files."""

from __future__ import annotations

import importlib.util
import inspect
import logging
import os
import sys
import weakref
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import anyio
from mcp.server.lowlevel.server import NotificationOptions
from mcp.server.mcpserver import MCPServer
from mcp.server.stdio import stdio_server
from mcp.server.mcpserver.prompts import Prompt
from mcp.shared.subscriptions import PromptsListChanged, ToolsListChanged
from mcp_types.version import MODERN_PROTOCOL_VERSIONS
from watchfiles import awatch

from dumont.skills import SkillsExtension, develop_mcp_skill

logger = logging.getLogger("dumont")

_MODULE_PREFIX = "_dumont_src"
_SKIP_DIRS = {"__pycache__"}


def _is_source_file(path: Path, root: Path) -> bool:
    if path.suffix != ".py":
        return False
    parts = path.relative_to(root).parts
    return not any(p.startswith(".") or p in _SKIP_DIRS for p in parts)


TOOL_PREFIX = "tool_"
"""Functions whose names start with this prefix become tools."""

PROMPT_PREFIX = "prompt_"
"""Functions whose names start with this prefix become prompts."""

_KINDS = {"tool": TOOL_PREFIX, "prompt": PROMPT_PREFIX}

Functions = dict[str, Callable[..., Any]]


def discover_functions(module: ModuleType, prefix: str = TOOL_PREFIX) -> Functions:
    """Functions defined in ``module`` itself whose names start with ``prefix``.

    They are keyed by their name without the prefix, so with the default
    ``tool_`` prefix ``tool_hello`` is keyed ``hello``. Functions the module
    imports from elsewhere are ignored.
    """
    return {
        name.removeprefix(prefix): obj
        for name, obj in vars(module).items()
        if name.startswith(prefix)
        and len(name) > len(prefix)
        and inspect.isfunction(obj)
        and obj.__module__ == module.__name__
    }


TOOLBOX_SUFFIX = "Toolbox"
"""Classes whose names end with this suffix are instantiated and their methods exposed."""


def discover_toolboxes(module: ModuleType) -> list[type]:
    """Toolbox classes defined in ``module`` itself.

    A toolbox class's name ends with ``Toolbox`` (``WeatherToolbox``). Classes the
    module imports from elsewhere, and abstract classes, are ignored.
    """
    return [
        obj
        for name, obj in vars(module).items()
        if name.endswith(TOOLBOX_SUFFIX)
        and len(name) > len(TOOLBOX_SUFFIX)
        and inspect.isclass(obj)
        and obj.__module__ == module.__name__
        and not inspect.isabstract(obj)
    ]


def discover_methods(toolbox: object, prefix: str = TOOL_PREFIX) -> Functions:
    """Methods of the instance ``toolbox`` whose names start with ``prefix``.

    They are keyed by their name without the prefix, like `discover_functions`.
    Inherited methods count, as do static and class methods.
    """
    found: Functions = {}
    for name in dir(type(toolbox)):
        if name.startswith(prefix) and len(name) > len(prefix):
            attr = getattr(toolbox, name)
            if inspect.ismethod(attr) or inspect.isfunction(attr):
                found[name.removeprefix(prefix)] = attr
    return found


DEV_ENV_VAR = "DUMONT_DEV"
"""Set this environment variable to ``0`` to stop serving the ``develop-mcp`` skill."""


def dev_skill_enabled() -> bool:
    """Whether to serve the ``develop-mcp`` skill: yes unless ``DUMONT_DEV`` is ``0``."""
    return os.environ.get(DEV_ENV_VAR, "").strip() != "0"


class Dumont(MCPServer):
    """An MCP server whose tools and prompts are functions in a source folder.

    Every ``.py`` file under ``source_dir`` is imported. Each function it
    defines whose name starts with ``tool_`` becomes a tool, and each one whose
    name starts with ``prompt_`` becomes a prompt, named without the prefix
    (``tool_hello`` becomes the tool ``hello``, ``prompt_review`` the prompt
    ``review``). A prompt's description is its function's docstring. Each class
    it defines whose name ends with ``Toolbox`` is instantiated with no
    arguments, and its ``tool_`` and ``prompt_`` methods are exposed the same
    way, sharing the instance until the next reload. While the
    server runs, the folder is watched and the tools and prompts are rebuilt
    whenever a file is added, edited or removed; connected clients are told
    the lists changed.

    The server also serves the ``develop-mcp`` skill through the MCP skills
    extension (see `dumont.skills`), telling an agent how to change its tools,
    unless the ``DUMONT_DEV`` environment variable is ``0``.
    """

    def __init__(self, source_dir: str | Path, name: str | None = None, **kwargs: Any) -> None:
        self.source_dir = Path(source_dir).resolve()
        if not self.source_dir.is_dir():
            raise NotADirectoryError(f"Not a directory: {self.source_dir}")
        name = name or self.source_dir.name
        extensions = list(kwargs.pop("extensions", ()))
        if dev_skill_enabled():
            extensions.append(SkillsExtension([develop_mcp_skill(name, self.source_dir)]))
        super().__init__(name=name, extensions=extensions, **kwargs)
        # Functions last loaded from each file, by kind ("tool", "prompt"); kept
        # when a file fails to load so a half-typed edit doesn't make them vanish.
        self._file_functions: dict[Path, dict[str, Functions]] = {}
        self._registered: dict[str, set[str]] = {kind: set() for kind in _KINDS}
        # Handshake-era client connections, told about tool changes directly.
        self._connections: weakref.WeakSet[Any] = weakref.WeakSet()
        self.reload()

    # -- loading ---------------------------------------------------------

    def _source_files(self) -> list[Path]:
        return sorted(p for p in self.source_dir.rglob("*.py") if _is_source_file(p, self.source_dir))

    def _purge_modules(self) -> None:
        """Drop cached modules from the source folder so edits are picked up."""
        for mod_name, mod in list(sys.modules.items()):
            file = getattr(mod, "__file__", None)
            if mod_name.startswith(_MODULE_PREFIX) or (
                file and Path(file).resolve().is_relative_to(self.source_dir)
            ):
                del sys.modules[mod_name]

    def _load_file(self, path: Path) -> dict[str, Functions]:
        rel = path.relative_to(self.source_dir).with_suffix("")
        mod_name = ".".join((_MODULE_PREFIX, *rel.parts))
        spec = importlib.util.spec_from_file_location(mod_name, path)
        if spec is None:
            raise ImportError(f"Cannot load {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = module
        try:
            # Compile from source rather than via the loader: cached bytecode is
            # keyed on whole-second mtime and size, so a quick edit that keeps
            # the file size would otherwise run stale code.
            code = compile(path.read_bytes(), str(path), "exec", dont_inherit=True)
            exec(code, module.__dict__)
        except BaseException:
            sys.modules.pop(mod_name, None)
            raise
        return self._collect(module, path)

    def _collect(self, module: ModuleType, path: Path) -> dict[str, Functions]:
        """The module's tool and prompt functions plus those of its toolboxes.

        Each toolbox class is instantiated with no arguments; if that raises,
        the file counts as failed to load.
        """
        sources: list[tuple[str, Callable[[str], Functions]]] = [
            ("", lambda prefix: discover_functions(module, prefix))
        ]
        for cls in discover_toolboxes(module):
            toolbox = cls()
            sources.append((f"{cls.__name__}.", lambda prefix, tb=toolbox: discover_methods(tb, prefix)))

        rel = path.relative_to(self.source_dir)
        collected: dict[str, Functions] = {}
        for kind, prefix in _KINDS.items():
            funcs: Functions = {}
            for owner, discover in sources:
                for name, fn in discover(prefix).items():
                    if name in funcs:
                        logger.warning("Duplicate %s %r (%s%s%s) in %s ignored", kind, name, owner, prefix, name, rel)
                        continue
                    funcs[name] = fn
            collected[kind] = funcs
        return collected

    def reload(self) -> None:
        """Re-scan the source folder and replace the tools and prompts."""
        src = str(self.source_dir)
        if src not in sys.path:
            sys.path.insert(0, src)  # lets source files import each other
        self._purge_modules()

        files = self._source_files()
        new_file_functions: dict[Path, dict[str, Functions]] = {}
        for path in files:
            try:
                new_file_functions[path] = self._load_file(path)
            except (Exception, SystemExit) as exc:  # user code may raise anything
                rel = path.relative_to(self.source_dir)
                logger.error("Failed to load %s: %s: %s", rel, type(exc).__name__, exc)
                if path in self._file_functions:
                    logger.warning("Keeping previous tools and prompts from %s", rel)
                    new_file_functions[path] = self._file_functions[path]
        self._file_functions = new_file_functions

        for kind in _KINDS:
            self._register(kind, new_file_functions, len(files))

    def _register(self, kind: str, file_functions: dict[Path, dict[str, Functions]], n_files: int) -> None:
        """Replace the registered functions of ``kind`` with those in ``file_functions``."""
        funcs: Functions = {}
        for path, by_kind in file_functions.items():
            for name, fn in by_kind[kind].items():
                if name in funcs:
                    logger.warning(
                        "Duplicate %s %r in %s ignored", kind, name, path.relative_to(self.source_dir)
                    )
                    continue
                funcs[name] = fn

        old_names = self._registered[kind]
        for name in old_names:
            if kind == "tool":
                self.remove_tool(name)
            else:
                self.remove_prompt(name)
        registered: set[str] = set()
        for name, fn in funcs.items():
            try:
                if kind == "tool":
                    self.add_tool(fn, name=name)
                else:
                    self.add_prompt(Prompt.from_function(fn, name=name, description=inspect.getdoc(fn)))
                registered.add(name)
            except Exception as exc:  # e.g. unsupported annotations
                logger.error("Cannot register %s %r: %s", kind, name, exc)
        self._registered[kind] = registered

        added, removed = registered - old_names, old_names - registered
        logger.info(
            "Loaded %d %s(s) from %d file(s)%s%s",
            len(registered),
            kind,
            n_files,
            f"; added: {', '.join(sorted(added))}" if added else "",
            f"; removed: {', '.join(sorted(removed))}" if removed else "",
        )

    # -- change notifications --------------------------------------------

    def _track(self, ctx: Any) -> None:
        # ServerSession is rebuilt per request; its Connection lives as long as
        # the client does. The SDK exposes no public accessor from here.
        connection = getattr(ctx.session, "_connection", None)
        if connection is not None and connection.protocol_version not in MODERN_PROTOCOL_VERSIONS:
            self._connections.add(connection)

    async def _handle_list_tools(self, ctx, params):  # type: ignore[override]
        self._track(ctx)
        return await super()._handle_list_tools(ctx, params)

    async def _handle_call_tool(self, ctx, params):  # type: ignore[override]
        self._track(ctx)
        return await super()._handle_call_tool(ctx, params)

    async def _handle_list_prompts(self, ctx, params):  # type: ignore[override]
        self._track(ctx)
        return await super()._handle_list_prompts(ctx, params)

    async def _handle_get_prompt(self, ctx, params):  # type: ignore[override]
        self._track(ctx)
        return await super()._handle_get_prompt(ctx, params)

    async def notify_tools_changed(self) -> None:
        """Tell connected clients that the tool and prompt lists changed."""
        # 2026-07-28+ clients receive it on their subscriptions/listen stream.
        await self._subscriptions.publish(ToolsListChanged())
        await self._subscriptions.publish(PromptsListChanged())
        # Older clients get plain notifications (best effort, never raises).
        for connection in list(self._connections):
            await connection.send_tool_list_changed()
            await connection.send_prompt_list_changed()

    async def watch(self) -> None:
        """Watch the source folder and reload on every change. Runs forever."""
        root = self.source_dir

        def watch_filter(_change: Any, path: str) -> bool:
            p = Path(path)
            return p.is_relative_to(root) and _is_source_file(p, root)

        logger.info("Watching %s for changes", root)
        async for changes in awatch(root, watch_filter=watch_filter):
            for change, path in sorted(changes, key=lambda c: c[1]):
                logger.info("%s: %s", change.name.lower(), Path(path).relative_to(root))
            self.reload()
            await self.notify_tools_changed()

    # -- running -----------------------------------------------------------

    async def run_stdio_async(self) -> None:
        """Serve over stdio while watching the source folder for changes."""
        server = self._lowlevel_server
        init_options = server.create_initialization_options(NotificationOptions(tools_changed=True, prompts_changed=True))
        async with stdio_server() as (read_stream, write_stream), anyio.create_task_group() as tg:
            tg.start_soon(self.watch)
            await server.run(read_stream, write_stream, init_options)
            tg.cancel_scope.cancel()


def serve(source_dir: str | Path, name: str | None = None) -> None:
    """Run a hot-reloading MCP server over stdio for ``source_dir``."""
    Dumont(source_dir, name=name).run("stdio")
