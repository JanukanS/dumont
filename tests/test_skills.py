import hashlib
from typing import Any

import anyio
import pytest
from mcp import Client
from mcp.shared.exceptions import MCPError
from mcp_types import Request
from pydantic import TypeAdapter

from dumont import Dumont
from dumont.skills import SKILLS_EXTENSION, Skill, parse_frontmatter

SKILL_URI = "skill://develop-mcp/SKILL.md"


class RawRequest(Request):
    """A request for a method the SDK has no typed model for."""

    params: dict[str, Any] | None = None


async def call(client: Client, method: str, params: dict[str, Any]) -> dict[str, Any]:
    request = RawRequest(method=method, params=params)
    return await client.session.send_request(request, TypeAdapter(dict[str, Any]))


@pytest.fixture
def server(tmp_path):
    src = tmp_path / "greeter"
    src.mkdir()
    return Dumont(src)


def test_develop_mcp_skill_over_mcp(server):
    async def main():
        async with Client(server) as client:
            assert SKILLS_EXTENSION in (client.server_capabilities.extensions or {})

            listed = await client.list_resources()
            [resource] = [r for r in listed.resources if r.uri == SKILL_URI]
            assert resource.mime_type == "text/markdown"
            assert resource.name == "develop-mcp"

            text = (await client.read_resource(SKILL_URI)).contents[0].text
            assert "greeter" in text
            assert str(server.source_dir) in text
            assert "$" not in text.split("---")[1]  # placeholders filled in

            skills = await call(client, "skills/list", {})
            assert skills["resultType"] == "complete"
            [entry] = skills["skills"]
            assert entry["uri"] == SKILL_URI
            assert entry["frontmatter"] == parse_frontmatter(text)
            data = text.encode()
            assert entry["resources"] == [
                {"uri": SKILL_URI, "digest": "sha256:" + hashlib.sha256(data).hexdigest(), "size": len(data)}
            ]

            got = await call(client, "skills/get", {"uri": SKILL_URI})
            assert got["skill"] == entry

            with pytest.raises(MCPError) as err:
                await call(client, "skills/get", {"uri": "skill://nope/SKILL.md"})
            assert err.value.error.code == -32602

    anyio.run(main)


def test_frontmatter_parsing():
    fields = parse_frontmatter("---\nname: x\ndescription: 'Does x: well'\n---\nbody\n")
    assert fields == {"name": "x", "description": "Does x: well"}
    with pytest.raises(ValueError):
        parse_frontmatter("no frontmatter")
    with pytest.raises(ValueError):
        parse_frontmatter("---\nname: x\n---\n")  # no description


def test_skill_path_must_end_with_name():
    with pytest.raises(ValueError):
        Skill("other", {"SKILL.md": "---\nname: x\ndescription: d\n---\n"})
