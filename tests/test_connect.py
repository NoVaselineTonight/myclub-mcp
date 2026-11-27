"""`connect`: add this server to Claude desktop's config without damaging what is there."""

import json
import sys

import pytest

from myclub_mcp import cli, connect


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    path = tmp_path / "Claude" / "claude_desktop_config.json"
    monkeypatch.setenv("MYCLUB_MCP_CLAUDE_CONFIG", str(path))
    return path


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_entry_points_at_this_python(config_file):
    assert connect.entry() == {"command": sys.executable, "args": ["-m", "myclub_mcp", "serve"]}


def test_creates_the_file_when_there_is_none(config_file, capsys):
    assert cli.main(["connect"]) == 0
    assert read(config_file) == {"mcpServers": {"myclub": connect.entry()}}
    assert "Restart Claude" in capsys.readouterr().out


def test_keeps_everything_else_in_the_file(config_file):
    config_file.parent.mkdir(parents=True)
    before = {"mcpServers": {"other": {"command": "x", "args": ["y"]}}, "theme": "dark", "nested": {"a": [1, 2]}}
    config_file.write_text(json.dumps(before), encoding="utf-8")
    assert cli.main(["connect"]) == 0
    after = read(config_file)
    assert after["mcpServers"]["other"] == before["mcpServers"]["other"]
    assert after["theme"] == "dark" and after["nested"] == {"a": [1, 2]}
    assert after["mcpServers"]["myclub"] == connect.entry()


def test_makes_one_backup_of_the_original(config_file):
    config_file.parent.mkdir(parents=True)
    config_file.write_text('{"theme": "dark"}', encoding="utf-8")
    cli.main(["connect"])
    cli.main(["connect"])
    backup = config_file.with_name(config_file.name + ".before-myclub")
    assert json.loads(backup.read_text(encoding="utf-8")) == {"theme": "dark"}


def test_running_twice_changes_nothing_more(config_file):
    cli.main(["connect"])
    first = config_file.read_text(encoding="utf-8")
    cli.main(["connect"])
    assert config_file.read_text(encoding="utf-8") == first


@pytest.mark.parametrize("content", ["{not json", "[1, 2]", '{"mcpServers": []}', ""])
def test_a_file_it_does_not_understand_is_left_alone(config_file, content, capsys):
    config_file.parent.mkdir(parents=True)
    config_file.write_text(content, encoding="utf-8")
    assert cli.main(["connect"]) == 1
    assert config_file.read_text(encoding="utf-8") == content
    assert "by hand" in capsys.readouterr().out


def test_print_only_shows_the_entry_and_writes_nothing(config_file, capsys):
    assert cli.main(["connect", "--print"]) == 0
    out = capsys.readouterr().out
    assert not config_file.exists()
    assert '"myclub"' in out and "claude mcp add" in out


def test_remove_takes_only_this_server_out(config_file):
    config_file.parent.mkdir(parents=True)
    config_file.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}}), encoding="utf-8")
    cli.main(["connect"])
    assert cli.main(["connect", "--remove"]) == 0
    assert read(config_file) == {"mcpServers": {"other": {"command": "x"}}}


def test_remove_when_not_connected_is_fine(config_file):
    assert cli.main(["connect", "--remove"]) == 0
    assert not config_file.exists()


def test_file_with_a_byte_order_mark_is_understood(config_file):
    config_file.parent.mkdir(parents=True)
    config_file.write_bytes(b"\xef\xbb\xbf" + b'{"theme": "dark"}')
    assert cli.main(["connect"]) == 0
    assert read(config_file)["theme"] == "dark"


def test_default_location_per_platform(monkeypatch, tmp_path):
    monkeypatch.delenv("MYCLUB_MCP_CLAUDE_CONFIG", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(connect.sys, "platform", "win32")
    assert connect.config_path() == tmp_path / "Claude" / "claude_desktop_config.json"
    monkeypatch.setattr(connect.sys, "platform", "darwin")
    assert connect.config_path().parts[-4:] == ("Library", "Application Support", "Claude", "claude_desktop_config.json")
