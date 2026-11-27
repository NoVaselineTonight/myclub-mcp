"""Add this server to Claude desktop's config file, carefully.

The file belongs to the user and may hold other servers and settings. Anything
this program does not fully understand is left untouched.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

NAME = "myclub"


def entry() -> dict:
    """How Claude should start this server: this very Python, as a module."""
    return {"command": sys.executable, "args": ["-m", "myclub_mcp", "serve"]}


def config_path() -> Path:
    override = os.environ.get("MYCLUB_MCP_CLAUDE_CONFIG")
    if override:
        return Path(override)
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Claude" / "claude_desktop_config.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "Claude" / "claude_desktop_config.json"


def config_paths() -> list[Path]:
    """Every Claude desktop config file on this computer: usually one.

    Claude desktop installed as a Windows app package (Microsoft Store / MSIX) keeps its own
    copy under Packages and is reported to ignore the usual file, so when that folder exists
    both are written. Not verified on a real MSIX install.
    """
    paths = [config_path()]
    local = os.environ.get("LOCALAPPDATA")
    if sys.platform == "win32" and local and not os.environ.get("MYCLUB_MCP_CLAUDE_CONFIG"):
        for folder in sorted(Path(local, "Packages").glob("Claude_*/LocalCache/Roaming/Claude")):
            if folder.is_dir():
                paths.append(folder / "claude_desktop_config.json")
    return paths


def manual_instructions() -> str:
    snippet = json.dumps({"mcpServers": {NAME: entry()}}, indent=2)
    command = entry()
    return (
        f"Claude desktop: add this to {config_path()}\n{snippet}\n\n"
        f'Claude Code: claude mcp add {NAME} -- "{command["command"]}" {" ".join(command["args"])}'
    )


class NotUnderstood(Exception):
    """The config file exists but is not something this program should rewrite."""


def _load(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (ValueError, OSError):
        raise NotUnderstood from None
    if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
        raise NotUnderstood
    return data


def _save(path: Path, data: dict, original_exists: bool) -> None:
    backup = path.with_name(path.name + ".before-myclub")
    if original_exists and not backup.exists():
        backup.write_bytes(path.read_bytes())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def add(path: Path | None = None) -> bool:
    """Returns True if the file was changed."""
    path = path or config_path()
    data = _load(path)
    servers = data.setdefault("mcpServers", {})
    if servers.get(NAME) == entry():
        return False
    servers[NAME] = entry()
    _save(path, data, path.exists())
    return True


def remove(path: Path | None = None) -> bool:
    path = path or config_path()
    data = _load(path)
    if NAME not in data.get("mcpServers", {}):
        return False
    del data["mcpServers"][NAME]
    _save(path, data, True)
    return True
