#!/bin/sh
# myclub-mcp installer for macOS and Linux.
#
# With one line, straight from GitHub (downloads the newest release):
#   sh -c "$(curl -fsSL https://raw.githubusercontent.com/NoVaselineTonight/myclub-mcp/main/install.sh)"
# Or from an unzipped download:
#   sh install.sh
#
# Installs into ~/.local/share/myclub-mcp, asks for your myClub login, and adds the server to Claude desktop.
set -e
TARGET="${MYCLUB_MCP_INSTALL_DIR:-$HOME/.local/share/myclub-mcp}"
RELEASE="${MYCLUB_MCP_ZIP:-https://github.com/NoVaselineTonight/myclub-mcp/releases/latest/download/myclub-mcp.zip}"

# Run as a file, the program is the one next to that file. Run with the one line above there
# is no such file ($0 is then just "sh"), and looking in the current folder instead could
# install whatever project happens to be there: the release is downloaded.
case "$0" in
  *install.sh) HERE="$(cd "$(dirname "$0")" && pwd)" ;;
  *) HERE="" ;;
esac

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

if [ -z "$HERE" ]; then
  # What to install: the .whl inside the newest release zip.
  WORK="$(mktemp -d)"
  trap 'rm -rf "$WORK"' EXIT
  echo "Downloading myclub-mcp ..."
  if [ -f "$RELEASE" ]; then
    cp "$RELEASE" "$WORK/myclub-mcp.zip"
  else
    curl -fsSL -o "$WORK/myclub-mcp.zip" "$RELEASE" || {
      echo "The download failed. Check the internet connection and run the same line again."
      exit 1
    }
  fi
  # Python is needed anyway, so it does the unzipping: not every system has unzip.
  "$PY" -m zipfile -e "$WORK/myclub-mcp.zip" "$WORK"
  PACKAGE="$(ls "$WORK"/*/myclub_mcp-*.whl 2>/dev/null | tail -n 1)"
  if [ -z "$PACKAGE" ]; then
    echo "The download does not contain the program. Try again later."
    exit 1
  fi
else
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
