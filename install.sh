#!/bin/sh
# myclub-mcp installer for macOS and Linux. Run:  sh install.sh
# Installs into ~/.local/share/myclub-mcp, asks for your myClub login, and adds the server to Claude desktop.
set -e
TARGET="${MYCLUB_MCP_INSTALL_DIR:-$HOME/.local/share/myclub-mcp}"
HERE="$(cd "$(dirname "$0")" && pwd)"

PY=""
for candidate in python3.13 python3.12 python3.11 python3; do
  if command -v "$candidate" >/dev/null 2>&1 &&
     "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
    PY="$candidate"
    break
  fi
done
if [ -z "$PY" ]; then
  echo "Python 3.11 or newer is needed. Install it from https://www.python.org/downloads/ and run this again."
  exit 1
fi

# What to install: the .whl next to this file (the release zip), or, when there is none,
# this folder itself (the source as downloaded from GitHub with Code, Download ZIP).
PACKAGE="$(ls "$HERE"/myclub_mcp-*.whl 2>/dev/null | tail -n 1)"
if [ -z "$PACKAGE" ] && [ -f "$HERE/pyproject.toml" ]; then
  PACKAGE="$HERE"
fi
if [ -z "$PACKAGE" ]; then
  echo "Could not find the program next to this installer."
  echo "Unzip the whole download first, then run install.sh from the unzipped folder."
  exit 1
fi

echo "Installing into $TARGET ..."
"$PY" -m venv "$TARGET/venv"
"$TARGET/venv/bin/python" -m pip install --quiet --upgrade pip
"$TARGET/venv/bin/python" -m pip install --quiet --upgrade "$PACKAGE" || {
  echo "The parts this program needs could not be downloaded. Check the internet connection and run this again."
  exit 1
}
# The same version number can carry newer code: always replace the program itself.
"$TARGET/venv/bin/python" -m pip install --quiet --force-reinstall --no-deps "$PACKAGE"

if [ "$MYCLUB_MCP_INSTALL_ONLY" = "1" ]; then exit 0; fi

echo
echo "Now your myClub login. Your password is typed here and stored only on this computer."
"$TARGET/venv/bin/python" -m myclub_mcp login || {
  echo "The program is installed, but the login did not finish, so it was not added to Claude. Run this again to retry."
  exit 1
}
echo
"$TARGET/venv/bin/python" -m myclub_mcp connect || {
  echo "The program is installed and you are logged in, but it could not be added to Claude desktop automatically."
  echo "The lines above say why and what to add by hand."
  exit 1
}
echo
echo "Done. Quit Claude desktop fully and open it again, then ask it: What do I have in myClub next week?"
echo "To log in again later, or to log out:"
echo "  $TARGET/venv/bin/python -m myclub_mcp login"
echo "  $TARGET/venv/bin/python -m myclub_mcp logout"
