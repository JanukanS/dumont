from unittest.mock import patch

import anyio
from click.testing import CliRunner

from dumont import Dumont
from dumont.cli import main


def test_init_creates_hello_tool(tmp_path):
    runner = CliRunner()
    target = tmp_path / "greeter"
    result = runner.invoke(main, ["init", str(target)])
    assert result.exit_code == 0, result.output
    server = Dumont(target)
    assert [t.name for t in anyio.run(server.list_tools)] == ["hello"]
    out = anyio.run(server.call_tool, "hello", {"name": "Ada"})
    assert "Hello, Ada!" in str(out)


def test_init_refuses_to_overwrite(tmp_path):
    runner = CliRunner()
    target = tmp_path / "greeter"
    assert runner.invoke(main, ["init", str(target)]).exit_code == 0
    result = runner.invoke(main, ["init", str(target)])
    assert result.exit_code != 0
    assert "already exists" in result.output


def test_bare_servername_runs(tmp_path):
    (tmp_path / "srv").mkdir()
    with patch("dumont.server.Dumont.run") as run:
        result = CliRunner().invoke(main, [str(tmp_path / "srv")])
    assert result.exit_code == 0, result.output
    run.assert_called_once_with("stdio")


def test_missing_folder_is_usage_error(tmp_path):
    result = CliRunner().invoke(main, [str(tmp_path / "nope")])
    assert result.exit_code == 2
    assert "dumont init" in result.output
