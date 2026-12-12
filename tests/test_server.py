import anyio
import pytest

from dumont import Dumont


def tool_names(server: Dumont) -> list[str]:
    return sorted(t.name for t in anyio.run(server.list_tools))


@pytest.fixture
def src(tmp_path):
    d = tmp_path / "myserver"
    d.mkdir()
    return d


def test_tool_functions_become_tools(src):
    (src / "a.py").write_text(
        "from os.path import join\n"
        "def tool_add(a: int, b: int) -> int:\n    return a + b\n"
        "def helper():\n    pass\n"
        "def _private():\n    pass\n"
        "def tool_():\n    pass\n"
        "tool_value = 3\n"
    )
    (src / "sub").mkdir()
    (src / "sub" / "b.py").write_text("def tool_greet(name: str) -> str:\n    return 'hi ' + name\n")
    server = Dumont(src)
    assert server.name == "myserver"
    assert tool_names(server) == ["add", "greet"]


def test_reload_picks_up_edits_and_removals(src):
    f = src / "a.py"
    f.write_text("def tool_one() -> int:\n    return 1\n")
    server = Dumont(src)
    assert tool_names(server) == ["one"]

    f.write_text("def tool_two() -> int:\n    return 2\n")
    server.reload()
    assert tool_names(server) == ["two"]

    f.unlink()
    server.reload()
    assert tool_names(server) == []


def test_broken_file_keeps_previous_tools(src):
    f = src / "a.py"
    f.write_text("def tool_one() -> int:\n    return 1\n")
    server = Dumont(src)
    f.write_text("def tool_one(:\n")
    server.reload()
    assert tool_names(server) == ["one"]


def test_edited_tool_runs_new_code(src):
    f = src / "a.py"
    f.write_text("def tool_val() -> int:\n    return 1\n")
    server = Dumont(src)
    f.write_text("def tool_val() -> int:\n    return 2\n")
    server.reload()
    result = anyio.run(server.call_tool, "val", {})
    assert "2" in str(result)


def test_missing_folder_raises(tmp_path):
    with pytest.raises(NotADirectoryError):
        Dumont(tmp_path / "nope")
