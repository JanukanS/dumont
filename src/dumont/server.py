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
from mcp.shared.subscriptions import ToolsListChanged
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


def discover_functions(module: ModuleType) -> dict[str, Callable[..., Any]]:
    """Tool functions defined in ``module`` itself, keyed by tool name.

    A tool function's name starts with ``tool_``; the tool is named without the
    prefix, so ``tool_hello`` becomes the tool ``hello``. Functions the module
    imports from elsewhere are ignored.
    """
    return {
        name.removeprefix(TOOL_PREFIX): obj
        for name, obj in vars(module).items()
        if name.startswith(TOOL_PREFIX)
        and len(name) > len(TOOL_PREFIX)
        and inspect.isfunction(obj)
        and obj.__module__ == module.__name__
    }


DEV_ENV_VAR = "DUMONT_DEV"
"""Set this environment variable to ``0`` to stop serving the ``develop-mcp`` skill."""


def dev_skill_enabled() -> bool:
    """Whether to serve the ``develop-mcp`` skill: yes unless ``DUMONT_DEV`` is ``0``."""
    return os.environ.get(DEV_ENV_VAR, "").strip() != "0"


class Dumont(MCPServer):
    """An MCP server whose tools are the ``tool_`` functions in a source folder.

    Every ``.py`` file under ``source_dir`` is imported, and each function it
    defines whose name starts with ``tool_`` becomes a tool, named without the
    prefix (``tool_hello`` becomes ``hello``). While
    the server runs, the folder is watched and the tools are rebuilt whenever a
    file is added, edited or removed; connected clients are told the tool list
    changed.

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
        # Tools last loaded from each file; kept when a file fails to load so a
        # half-typed edit doesn't make its tools vanish.
        self._file_tools: dict[Path, dict[str, Callable[..., Any]]] = {}
        self._tool_names: set[str] = set()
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

    def _load_file(self, path: Path) -> dict[str, Callable[..., Any]]:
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
        return discover_functions(module)

    def reload(self) -> None:
        """Re-scan the source folder and replace the tool set."""
        src = str(self.source_dir)
        if src not in sys.path:
            sys.path.insert(0, src)  # lets source files import each other
        self._purge_modules()

        files = self._source_files()
        new_file_tools: dict[Path, dict[str, Callable[..., Any]]] = {}
        for path in files:
            try:
                new_file_tools[path] = self._load_file(path)
            except (Exception, SystemExit) as exc:  # user code may raise anything
                rel = path.relative_to(self.source_dir)
                logger.error("Failed to load %s: %s: %s", rel, type(exc).__name__, exc)
                if path in self._file_tools:
                    logger.warning("Keeping previous tools from %s", rel)
                    new_file_tools[path] = self._file_tools[path]
        self._file_tools = new_file_tools

        tools: dict[str, Callable[..., Any]] = {}
        for path, funcs in new_file_tools.items():
            for name, fn in funcs.items():
                if name in tools:
                    logger.warning(
                        "Duplicate tool %r in %s ignored", name, path.relative_to(self.source_dir)
                    )
                    continue
                tools[name] = fn

        old_names = set(self._tool_names)
        for name in old_names:
            self.remove_tool(name)
        registered: set[str] = set()
        for name, fn in tools.items():
            try:
                self.add_tool(fn, name=name)
                registered.add(name)
            except Exception as exc:  # e.g. unsupported annotations
                logger.error("Cannot register tool %r: %s", name, exc)
        self._tool_names = registered

        added, removed = registered - old_names, old_names - registered
        logger.info(
            "Loaded %d tool(s) from %d file(s)%s%s",
            len(registered),
            len(files),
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

    async def notify_tools_changed(self) -> None:
        """Tell connected clients that the tool list changed."""
        # 2026-07-28+ clients receive it on their subscriptions/listen stream.
        await self._subscriptions.publish(ToolsListChanged())
        # Older clients get a plain notification (best effort, never raises).
        for connection in list(self._connections):
            await connection.send_tool_list_changed()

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
        init_options = server.create_initialization_options(NotificationOptions(tools_changed=True))
        async with stdio_server() as (read_stream, write_stream), anyio.create_task_group() as tg:
            tg.start_soon(self.watch)
            await server.run(read_stream, write_stream, init_options)
            tg.cancel_scope.cancel()


def serve(source_dir: str | Path, name: str | None = None) -> None:
    """Run a hot-reloading MCP server over stdio for ``source_dir``."""
    Dumont(source_dir, name=name).run("stdio")
