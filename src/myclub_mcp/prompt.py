"""A password prompt that shows a star per character and accepts paste.

Python's getpass shows nothing at all on Windows, which makes typing and
pasting look broken. read_secret is the testable core; read_password picks
the right keyboard source for the platform.
"""

from __future__ import annotations

import getpass
import sys
from typing import Callable, TextIO

ENTER = ("\r", "\n")
BACKSPACE = ("\x08", "\x7f")
CTRL_C = "\x03"
CTRL_V = "\x16"
KEY_PREFIXES = ("\x00", "\xe0")  # arrow/function keys arrive as prefix + code


def read_secret(
    prompt: str,
    getch: Callable[[], str],
    clipboard: Callable[[], str],
    out: TextIO,
    pending: Callable[[], bool] = lambda: True,
) -> str:
    """pending says whether another key is already waiting (msvcrt.kbhit)."""
    out.write(prompt)
    out.flush()
    chars: list[str] = []

    def add(text: str) -> None:
        chars.extend(text)
        out.write("*" * len(text))

    while True:
        key = getch()
        if "\ud800" <= key <= "\udbff":
            # A character outside the basic plane (an emoji) arrives as two halves: join them.
            key = (key + getch()).encode("utf-16", "surrogatepass").decode("utf-16", "replace")
            add(key)
            out.flush()
            continue
        if key == "\xe0" and not pending():
            # "\xe0" is the arrow-key prefix, but it is also the letter à. A real arrow key has
            # its second half waiting at once; a typed à has nothing behind it.
            add(key)
            out.flush()
            continue
        if key in ENTER:
            out.write("\n")
            out.flush()
            return "".join(chars)
        if key == CTRL_C:
            out.write("\n")
            raise KeyboardInterrupt
        if key in KEY_PREFIXES:
            getch()
        elif key in BACKSPACE:
            if chars:
                chars.pop()
                out.write("\b \b")
        elif key == CTRL_V:
            try:
                lines = clipboard().splitlines()
            except Exception:
                lines = []
            if lines:
                add(lines[0])
        elif key >= " ":
            add(key)
        out.flush()


def _windows_clipboard() -> str:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]

    cf_unicodetext = 13
    if not user32.OpenClipboard(None):
        return ""
    try:
        handle = user32.GetClipboardData(cf_unicodetext)
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return ""
        try:
            return ctypes.wstring_at(pointer)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def read_password(prompt: str) -> str:
    if sys.platform == "win32" and sys.stdin is not None and sys.stdin.isatty():
        import msvcrt

        return read_secret(
            prompt + " (shown as *, Ctrl+V pastes): ", msvcrt.getwch, _windows_clipboard, sys.stdout, msvcrt.kbhit
        )
    return getpass.getpass(prompt + " (nothing is shown while you type): ")
