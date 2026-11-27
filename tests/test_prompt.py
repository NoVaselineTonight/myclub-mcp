import io

import pytest

from myclub_mcp.prompt import read_secret


def keys(text):
    feed = iter(text)
    return lambda: next(feed)


def run(text, clipboard=lambda: ""):
    out = io.StringIO()
    value = read_secret("Password: ", keys(text), clipboard, out)
    return value, out.getvalue()


def test_typed_characters_come_back_and_are_shown_as_stars():
    value, shown = run("hunter2\r")
    assert value == "hunter2"
    assert shown.startswith("Password: *******")
    assert "hunter2" not in shown
    assert shown.endswith("\n")


def test_newline_also_ends_input():
    assert run("abc\n")[0] == "abc"


def test_backspace_removes_the_last_character():
    value, shown = run("abx\x08c\r")
    assert value == "abc"
    assert "\b \b" in shown


def test_backspace_on_empty_input_does_nothing():
    value, shown = run("\x08a\r")
    assert value == "a"
    assert "\b \b" not in shown


def test_ctrl_v_pastes_the_clipboard():
    value, shown = run("\x16\r", clipboard=lambda: "p4ss*word%\r\n")
    assert value == "p4ss*word%"
    assert shown.count("*") == len("p4ss*word%")
    assert "p4ss" not in shown


def test_paste_delivered_as_keystrokes_works_too():
    assert run("*563-pasted-chars\r")[0] == "*563-pasted-chars"


def test_ctrl_c_cancels():
    with pytest.raises(KeyboardInterrupt):
        run("ab\x03")


@pytest.mark.parametrize("prefix", ["\x00", "\xe0"])
def test_arrow_and_function_keys_are_ignored(prefix):
    assert run(f"a{prefix}Hb\r")[0] == "ab"


def test_other_control_characters_are_ignored():
    assert run("a\x1b\x01b\r")[0] == "ab"


def test_clipboard_failure_does_not_crash():
    def broken():
        raise OSError("clipboard busy")

    assert run("a\x16b\r", clipboard=broken)[0] == "ab"
