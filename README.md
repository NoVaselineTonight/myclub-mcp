# myclub-mcp

Lets Claude read your myClub events and mark you in or out.

It runs on your own computer and signs in to your club's myClub site as you. It is unofficial: it reads the same pages you see in the browser, so it can break if myClub changes them.

Suomeksi: katso [LUEMINUT.md](LUEMINUT.md).

## What you can ask Claude

- "What do I have in myClub next week?"
- "Who's coming to Tuesday's practice?"
- "Mark me in for all Tuesday practices of LePy tytöt 2014 until Christmas."
- "Mark me out on Friday, reason: travelling."
- "Which of my December events haven't I answered?"
- "Put my kid in for all practices next week." (when your login also holds your child)

## What it can and cannot do

| | |
|---|---|
| Read your upcoming events | Yes, the whole season myClub lists |
| Read who is in / out / unanswered | Yes, for your own events, as far as myClub shows it to you |
| Mark **you** (or a child on your own login) in or out, or clear the answer | Yes, after showing you the list first |
| Events that cost money | Only after a separate, explicit yes to that price |
| Sign-up events with limited spots | No. Register in myClub |
| Past events | No. myClub only lists upcoming events to members |
| Mark anyone outside your own login, edit events, send messages, coach/admin area | No. The server refuses these requests in code |
| Logins with several members (a parent with children) | Yes. Say whose events you mean ("me", or the child's name). If you don't, Claude asks. See [the end of this page](#one-login-several-members) |

## Privacy: what the AI gets to see

The program runs on your own computer. When you ask Claude something, Claude asks the program, and only this is handed over:

| From myClub | Handed to Claude |
|---|---|
| Your own upcoming events | Name, date and time, group, venue, category, how many are coming, your own in/out answer, price, spots left |
| The participant lists of your own events | **Each person's name and role (player, coach, ...). Nothing else.** |
| The members on your own login (you and your children) | Their names |

**No other personal data about players or anyone else is given to the AI.** No phone numbers, email addresses, home addresses, dates of birth, guardians, photos, shirt numbers, member numbers, health notes, invoices or messages.

How that is kept true:

- The program can only open three kinds of pages: your event list, the details of those events, and the participant lists of events on your own list. Member profiles, contact cards, invoices and messages are not on its allowlist, so those requests are refused in code before they are sent.
- myClub's participant page also carries each person's member number, photo, shirt number and a link to their contact card. The program drops all of that and keeps only the name and the role. `tests/test_privacy.py` fails if anything more ever gets through.
- Your password is never shown to Claude. You type it into the installer's own window and it stays on your computer.
- There is no server of ours and no statistics. The program talks to your club's myClub site and to nothing else.

What you should still know: the names you ask about become part of your conversation with Claude, just like anything you type there. If you mark yourself out with a reason, that reason goes to the event's organisers through myClub, as it does when you type it on the site.

## Install

You need two things first:

- [Claude desktop](https://claude.ai/download), installed and opened once.
- [Python](https://www.python.org/downloads/) 3.11 or newer. On Windows, tick **Add python.exe to PATH** on the first screen of its installer.

Then paste one line into a terminal.

**Windows**: open PowerShell (press the Windows key, type `PowerShell`, press Enter) and paste:

```powershell
irm https://raw.githubusercontent.com/NoVaselineTonight/myclub-mcp/main/install.ps1 | iex
```

**macOS or Linux**: open Terminal and paste:

```sh
sh -c "$(curl -fsSL https://raw.githubusercontent.com/NoVaselineTonight/myclub-mcp/main/install.sh)"
```

It downloads the newest release and installs it. After that:

1. **Answer its questions**: your club (the part before `.myclub.fi`, for example `lepy`), your myClub email and password, and whether to stay logged in.
2. **Restart Claude desktop**: quit it fully (on Windows also from the icon near the clock), then open it again.
3. **Try it**: ask Claude "What do I have in myClub next week?"

The installer puts the program in your user folder, stores your login on your computer only, and adds the server to Claude desktop. If your computer refuses to run the installer or the program, your organisation's security settings are blocking it; ask whoever manages the computer.

To update later, paste the same line again.

### Without a terminal

1. **Download** [myclub-mcp.zip](https://github.com/NoVaselineTonight/myclub-mcp/releases/latest/download/myclub-mcp.zip). (The green **Code** button, then **Download ZIP**, works too.)
2. **Unzip it**: right-click the zip, choose **Extract All**. Running the installer from inside the zip does not work.
3. **Run the installer** from the unzipped folder.
   - Windows: double-click `install.cmd`. If Windows shows "Windows protected your PC", click **More info**, then **Run anyway**.
   - macOS: open Terminal, type `sh ` (with a space), drag `install.sh` into the window and press Enter.

Then continue with the three steps above.

### Log in again, log out, remove it

On Windows the installer leaves three shortcuts in the folder `%LOCALAPPDATA%\myclub-mcp` (paste that into File Explorer's address bar). Double-click the one you need:

| Shortcut | What it does |
|---|---|
| `login.cmd` | Logs in again, for example after changing your myClub password or when another family member wants to use it. |
| `logout.cmd` | Removes the stored password and session. Claude can no longer read your myClub until you log in again. |
| `uninstall.cmd` | Logs out, takes the server out of Claude desktop and deletes your saved club name and email. Afterwards delete the folder itself. |

On macOS the same is done in Terminal: `~/.local/share/myclub-mcp/venv/bin/python -m myclub_mcp login` (or `logout`, or `connect --remove`).

### By hand

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install myclub_mcp-x.y.z-py3-none-any.whl
.\venv\Scripts\python.exe -m myclub_mcp login
.\venv\Scripts\python.exe -m myclub_mcp connect
```

## Commands

After the installer, `python` below means the program's own copy: `"%LOCALAPPDATA%\myclub-mcp\venv\Scripts\python.exe"` on Windows, `~/.local/share/myclub-mcp/venv/bin/python` on macOS/Linux.

| Command | What it does |
|---|---|
| `python -m myclub_mcp login` | Stores your myClub login on this computer. Asks whether to stay logged in. |
| `python -m myclub_mcp logout` | Removes the stored password and session. |
| `python -m myclub_mcp check` | Read-only test against myClub. Prints counts, no names. On a login with several members, add `--member` and the name. |
| `python -m myclub_mcp connect` | Adds the server to Claude desktop. `--print` only shows what to add; `--remove` takes it out. |
| `python -m myclub_mcp serve` | Runs the server. Claude starts this itself. |

## How it keeps your account safe

- **One gate.** Every request passes an allowlist (`src/myclub_mcp/gate.py`): your club's sign-in page, your event list and details, participant lists of your own events, the in/out request for an event you named, and the switch to a member of your own login that you named. The address, the query and the form fields are all pinned. Everything else is refused before it is sent.
- **Never the wrong person.** On a login with several members nothing is read or changed until one is named. After switching, the page must show that member as the current one, or the program stops. A preview shown for one member cannot be confirmed for another.
- **Preview first, enforced.** A change is only carried out if exactly that request was previewed in the last 30 minutes and nothing has changed since. Otherwise you get a new preview and nothing is sent.
- **Read back.** After each change the event is re-read from myClub. A row counts as done only if myClub shows the new status. If that can't be confirmed, it says so and stops.
- **Money needs its own yes.** An event that costs or may cost money is left alone unless you accept that specific price.
- **Your password** is stored only in the operating system's credential store, and only if you choose to stay logged in.

To turn marking off completely, add `"writes_enabled": false` to `%APPDATA%\myclub-mcp\config.json` (macOS/Linux: `~/.config/myclub-mcp/config.json`).

## For developers

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e . pytest build
.\.venv\Scripts\python.exe -m pytest -q                       # offline tests, against a stand-in for myClub
.\.venv\Scripts\python.exe -m pytest tests/live --live -s     # read-only tests against the real site (needs login)
.\.venv\Scripts\python.exe packaging/build_release.py         # builds dist/myclub-mcp-x.y.z.zip
```

Tests that really mark you in and out only touch the events you name, and put each one back:

```powershell
$env:MYCLUB_LIVE_EVENTS = "123,456"
.\.venv\Scripts\python.exe -m pytest tests/live/test_live_write.py --live-write -s
```

Test pages are built by `tests/make_fixtures.py` with placeholder names. Never commit real pages: `captures/` is git-ignored for that reason.

## One login, several members

A parent's myClub login often also holds their children. The program then acts as one member at a time, the one you name: "what does Liisa have next week?", "mark me in on Tuesday". If it is not clear who you mean, Claude asks instead of guessing, and every answer says whose events it is about.

It switches member the same way the menu at the top right of myClub does, and then checks on the page that myClub really switched before it reads or changes anything. If it cannot confirm that, it stops with a message.

This part is new in 0.2 and has so far only been tested against a stand-in for myClub, not with a real family login. If it stops with a message on yours, nothing was changed; please [report it](https://github.com/NoVaselineTonight/myclub-mcp/issues).
