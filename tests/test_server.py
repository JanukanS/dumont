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


def prompts(server: Dumont) -> dict[str, object]:
    return {p.name: p for p in anyio.run(server.list_prompts)}


def test_prompt_functions_become_prompts(src):
    (src / "a.py").write_text(
        "def prompt_review(code: str, language: str = 'python') -> str:\n"
        "    '''Review a piece of code.\n\n    Points out bugs first.\n    '''\n"
        "    return f'Review this {language} code:\\n{code}'\n"
        "def tool_review() -> str:\n    return 'a tool, not a prompt'\n"
        "def prompt_():\n    pass\n"
        "def helper():\n    pass\n"
    )
    server = Dumont(src)
    found = prompts(server)
    assert list(found) == ["review"]
    review = found["review"]
    assert review.description == "Review a piece of code.\n\nPoints out bugs first."
    assert [(a.name, a.required) for a in review.arguments] == [("code", True), ("language", False)]
    assert tool_names(server) == ["review"]  # tools and prompts have separate names

    result = anyio.run(server.get_prompt, "review", {"code": "x = 1"})
    assert result.messages[0].content.text == "Review this python code:\nx = 1"


def test_prompts_reload(src):
    f = src / "a.py"
    f.write_text("def prompt_one() -> str:\n    '''First.'''\n    return '1'\n")
    server = Dumont(src)
    assert list(prompts(server)) == ["one"]

    f.write_text("def prompt_two() -> str:\n    '''Second.'''\n    return '2'\n")
    server.reload()
    assert list(prompts(server)) == ["two"]

    f.write_text("def prompt_two(:\n")  # broken: keeps the previous prompts
    server.reload()
    assert list(prompts(server)) == ["two"]

    f.unlink()
    server.reload()
    assert prompts(server) == {}


def test_toolbox_methods_become_tools_and_prompts(src):
    (src / "box.py").write_text(
        "class BaseToolbox:\n"  # defined here and not abstract: also a toolbox
        "    def tool_shared(self) -> str:\n        return 'shared'\n"
        "class CounterToolbox(BaseToolbox):\n"
        "    def __init__(self):\n        self.count = 0\n"
        "    def tool_increment(self, by: int = 1) -> int:\n"
        "        '''Add to the counter.'''\n"
        "        self.count += by\n        return self.count\n"
        "    def prompt_status(self) -> str:\n"
        "        '''Report the counter.'''\n"
        "        return f'The counter is {self.count}'\n"
        "    @staticmethod\n"
        "    def tool_double(x: int) -> int:\n        return 2 * x\n"
        "    def helper(self):\n        pass\n"
        "class Toolbox:\n"  # the bare suffix is not a toolbox
        "    def tool_bare(self):\n        pass\n"
        "class NotAToolboxHelper:\n"
        "    def tool_hidden(self):\n        pass\n"
    )
    server = Dumont(src)
    assert tool_names(server) == ["double", "increment", "shared"]
    assert list(prompts(server)) == ["status"]
    assert prompts(server)["status"].description == "Report the counter."

    # Methods share one instance, so state persists between calls.
    anyio.run(server.call_tool, "increment", {"by": 2})
    anyio.run(server.call_tool, "increment", {})
    result = anyio.run(server.get_prompt, "status", {})
    assert result.messages[0].content.text == "The counter is 3"

    # A reload makes a fresh instance.
    server.reload()
    result = anyio.run(server.get_prompt, "status", {})
    assert result.messages[0].content.text == "The counter is 0"


def test_toolbox_imported_from_another_file_is_not_instantiated_twice(src):
    (src / "a.py").write_text(
        "class GreetToolbox:\n    def tool_greet(self) -> str:\n        return 'hi'\n"
    )
    (src / "b.py").write_text("from a import GreetToolbox\n")
    server = Dumont(src)
    assert tool_names(server) == ["greet"]


def test_toolbox_that_fails_to_construct_keeps_previous_tools(src):
    f = src / "box.py"
    f.write_text("class OkToolbox:\n    def tool_one(self) -> int:\n        return 1\n")
    server = Dumont(src)
    assert tool_names(server) == ["one"]

    f.write_text(
        "class OkToolbox:\n"
        "    def __init__(self, needed):\n        pass\n"
        "    def tool_two(self) -> int:\n        return 2\n"
    )
    server.reload()
    assert tool_names(server) == ["one"]


def test_toolbox_and_function_with_same_tool_name(src):
    (src / "a.py").write_text(
        "def tool_ping() -> str:\n    return 'function'\n"
        "class PingToolbox:\n    def tool_ping(self) -> str:\n        return 'method'\n"
    )
    server = Dumont(src)
    assert tool_names(server) == ["ping"]
    assert "function" in str(anyio.run(server.call_tool, "ping", {}))
