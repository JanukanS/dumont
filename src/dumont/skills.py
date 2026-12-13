"""Serve Agent Skills over MCP (the ``io.modelcontextprotocol/skills`` extension).

Implements the server side of SEP-2640: each file of a skill is an MCP resource at
``skill://<skill-path>/<file>``, and the ``skills/list`` and ``skills/get`` methods
return each skill's frontmatter and a manifest of its files (URI, SHA-256 digest
and size). Clients that do not know the extension can still find the skills with
``resources/list`` and read them with ``resources/read``.

Every Dumont server serves one skill, ``develop-mcp``, which explains how to add,
change and remove the server's tools by editing its source folder.
"""

from __future__ import annotations

import hashlib
import mimetypes
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from string import Template
from typing import Any

from mcp.server.extension import Extension, MethodBinding, ResourceBinding
from mcp.server.mcpserver.resources import TextResource
from mcp.shared.exceptions import MCPError
from mcp_types import PaginatedRequestParams, RequestParams
from mcp_types.jsonrpc import INVALID_PARAMS

SKILLS_EXTENSION = "io.modelcontextprotocol/skills"
"""The extension identifier advertised under ``capabilities.extensions``."""

SKILL_SCHEME = "skill://"

_TTL_MS = 300_000


def parse_frontmatter(text: str) -> dict[str, str]:
    """The flat ``key: value`` pairs of a SKILL.md's leading ``---`` block.

    Only plain one-line scalar values are supported, which is all the skills
    Dumont ships need; quoted values are unquoted.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("SKILL.md must begin with a '---' frontmatter block")
    fields: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition(":")
        if not sep:
            raise ValueError(f"Malformed frontmatter line: {line!r}")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        fields[key.strip()] = value
    else:
        raise ValueError("SKILL.md frontmatter is not closed with '---'")
    for required in ("name", "description"):
        if not fields.get(required):
            raise ValueError(f"SKILL.md frontmatter needs a {required!r}")
    return fields


@dataclass(frozen=True)
class Skill:
    """One skill: its path under ``skill://`` and its files' contents.

    ``files`` maps each file's path inside the skill (``SKILL.md``,
    ``references/x.md``, ...) to its text. The last segment of ``path`` must be
    the skill's ``name``.
    """

    path: str
    files: Mapping[str, str]

    def __post_init__(self) -> None:
        if "SKILL.md" not in self.files:
            raise ValueError(f"Skill {self.path!r} has no SKILL.md")
        name = self.frontmatter["name"]
        if self.path.rsplit("/", 1)[-1] != name:
            raise ValueError(f"Skill path {self.path!r} must end with its name {name!r}")

    @property
    def frontmatter(self) -> dict[str, str]:
        return parse_frontmatter(self.files["SKILL.md"])

    @property
    def uri(self) -> str:
        """The URI of the skill's SKILL.md, which identifies the skill."""
        return self.file_uri("SKILL.md")

    def file_uri(self, file: str) -> str:
        return f"{SKILL_SCHEME}{self.path}/{file}"

    def entry(self) -> dict[str, Any]:
        """The skill as it appears in ``skills/list`` and ``skills/get``."""
        resources = []
        for file, text in sorted(self.files.items()):
            data = text.encode()
            resources.append(
                {
                    "uri": self.file_uri(file),
                    "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
                    "size": len(data),
                }
            )
        return {"uri": self.uri, "frontmatter": self.frontmatter, "resources": resources}

    def resources(self) -> list[TextResource]:
        """One MCP resource per file of the skill."""
        frontmatter = self.frontmatter
        out = []
        for file, text in sorted(self.files.items()):
            if file == "SKILL.md":
                name, description, mime = frontmatter["name"], frontmatter["description"], "text/markdown"
            else:
                name, description = f"{frontmatter['name']}/{file}", None
                mime = mimetypes.guess_type(file)[0] or "text/plain"
                if file.endswith(".md"):
                    mime = "text/markdown"
            out.append(
                TextResource(uri=self.file_uri(file), name=name, description=description, mime_type=mime, text=text)
            )
        return out


class GetSkillParams(RequestParams):
    """Params of ``skills/get``."""

    uri: str


class SkillsExtension(Extension):
    """Serves a fixed set of skills as ``skill://`` resources plus ``skills/list`` and ``skills/get``."""

    identifier = SKILLS_EXTENSION

    def __init__(self, skills: Sequence[Skill]) -> None:
        self.skills = {skill.uri: skill for skill in skills}
        if len(self.skills) != len(skills):
            raise ValueError("Two skills share a path")

    def resources(self) -> Sequence[ResourceBinding]:
        return [ResourceBinding(r) for skill in self.skills.values() for r in skill.resources()]

    def methods(self) -> Sequence[MethodBinding]:
        return [
            MethodBinding("skills/list", PaginatedRequestParams, self._list),
            MethodBinding("skills/get", GetSkillParams, self._get),
        ]

    async def _list(self, _ctx: Any, _params: PaginatedRequestParams) -> dict[str, Any]:
        return {
            "resultType": "complete",
            "skills": [skill.entry() for skill in self.skills.values()],
            "ttlMs": _TTL_MS,
            "cacheScope": "public",
        }

    async def _get(self, _ctx: Any, params: GetSkillParams) -> dict[str, Any]:
        skill = self.skills.get(params.uri)
        if skill is None:
            raise MCPError(INVALID_PARAMS, f"Unknown skill: {params.uri}")
        return {"resultType": "complete", "skill": skill.entry(), "ttlMs": _TTL_MS, "cacheScope": "public"}


def develop_mcp_skill(server_name: str, source_dir: str | Path) -> Skill:
    """The ``develop-mcp`` skill, filled in with this server's name and folder."""
    template = files("dumont").joinpath("skill_templates", "develop-mcp", "SKILL.md").read_text()
    text = Template(template).safe_substitute(server_name=server_name, source_dir=str(source_dir))
    return Skill("develop-mcp", {"SKILL.md": text})
