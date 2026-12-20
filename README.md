<!-- SPDX-License-Identifier: MIT -->
# MOO: In Words

Play Master of Orion (1993) as text.

Status: tested on Ubuntu 24.04 with the one supported version of the game; TESTING.md says what was and was
not tested.

MOO: In Words is a tool for Master of Orion, the 1993 DOS game. It lets a person or a program play
their own copy of the game as plain text: each screen comes out as a short text snapshot with
numbered actions, and an action is taken by its number. It works through a small hook added to
DOSBox 0.74-3. The game's files and code are never changed; the hook answers the game's own input
wait the way a click or key press would.

MOO: In Words is an independent project. It is not affiliated with, endorsed by or connected to the
owners or publishers of Master of Orion, or to the DOSBox project.

## Provenance

- The original work here is the hook, the front end, the tests and the documents. The DOSBox patch
  also carries, as any patch must, a few unchanged lines of the DOSBox source around each change.
- It holds no code from the game in any form, no game bytes, game text, graphics or sound,
  no saves, and no copy-check material.
- You supply your own copy of the game, and owning it legitimately is your responsibility. Buy it:
  **Master of Orion 1+2 on GOG** — https://www.gog.com/en/game/master_of_orion_1_2 (DRM-free). The
  launcher checks the version of its two program files by MD5 hash and refuses any other version;
  the hashes say nothing about where a copy came from. No copy of the game itself is offered or
  linked here; the link above is to the store page where it is sold.
- The DOSBox part is a patch only, with no binaries; you build DOSBox yourself from its official
  0.74-3 source release.

## Licences

The DOSBox patch and hook (dosbox/) are GPL-2.0-or-later, like DOSBox itself. The Python front end,
its tests and these documents are MIT. The two parts are kept at arm's length: they talk only
through text commands and files and are never linked or loaded into one program. LICENSING.md has
the details; every file carries an SPDX line naming its licence.

## Contents

| Path | What it is |
| --- | --- |
| README.md | this file |
| LICENSING.md | which licence applies where, and why the two parts stay separate |
| BUILD-AND-RUN.md | how to build the hooked DOSBox and play a game as text, for someone starting from nothing, with a first-game walkthrough |
| INTERFACE-DESIGN.md | how it works: the seam, the field table, what the text shows (fairness allowlist), what it refuses (cheat deny list), and what is not yet tested |
| TESTING.md | what was tested, and how |
| WRITEUP-OUTLINE.md | draft outline for a public write-up |
| SHA256SUMS | checksums of every other file here |
| .gitignore | keeps answer files, saves, logs and everything else a run makes out of any commit |
| dosbox/LICENSE | GPL-2.0 text |
| dosbox/dosbox-0.74-3-moohook.diff | patch against the DOSBox 0.74-3 source release: four small hunks plus the new file src/cpu/moohook.h |
| dosbox/moohook.h | the hook itself (also inside the patch), for reading |
| dosbox/dosbox.conf | the configuration every test run used |
| frontend/LICENSE | MIT text |
| frontend/moo1text.py | the text front end: reads the hook's memory export, prints the snapshot and actions, sends answers |
| frontend/parse_mz.py | reads the layout of Borland MZ executables with overlays; the front end uses it to place a return address |
| frontend/moorun.py | checks the game version, makes a disposable run folder from a copy of the game and starts DOSBox in it |
| frontend/moo | one wrapper for start, show, do, pick, save, keep and stop |
| tests/LICENSE | MIT text |
| tests/check_copy_answer_never_logged.py | runs the front end against a fake copy-check screen and reads the hook's source; fails if the choice shows up in the command file, the logs or printed output, or if the hook's copy-check code logs a value |
| tests/check_chart_reader.py | checks the copy-check chart reader without a chart: with no chart file nothing is named and no screenshot is asked for; its picture readers work; on made-up shapes, a chart picture of the game picture's shape wins and ties are refused; its code holds no name list |
| tests/check_version_guard.py | checks that a wrong game version is refused before anything is created or changed |
| tests/scan_for_answer_like.py | scans a folder for anything answer-like and for files that must never ship |

## What you need

- Your own copy of Master of Orion for DOS, in the one supported version, identified by hash only:
  ORION.EXE MD5 b3d04fca9a7714bd92178b98c0119bc0 and STARMAP.EXE MD5 fb27ca6143eb9eee185b6a89b24b3b7a.
  Other versions will not work, and the launcher refuses them.
- A Unix-like system with a C++ compiler, SDL 1.2 development files, Python 3 and a POSIX shell (tested on
  Ubuntu 24.04 with GCC 13 and Python 3.13).
- The game's ship chart, if the game asks its usual copy-protection question: the GOG release's
  ReferenceCard.pdf in the game folder, read by the front end (see below), or a printed chart. You supply
  the choice; the hook passes your choice to the game as the answer. The interface holds
  no answers (see INTERFACE-DESIGN.md).

**The copy-protection question and your ship chart:** now and then the game shows a ship picture and asks
which of eight names it is, from the ship identification chart that comes with the game. The GOG release
puts that chart in the game folder as ReferenceCard.pdf. When that file is there (and pdftotext and pdftoppm
from poppler-utils are installed), the front end reads it while you play: it finds the chart picture that
looks like the game's picture and gives you the name your chart prints beside it. Nothing from the chart is
stored or logged, and this set holds no ship names. Without the chart file the ship is left unnamed, and
answering needs the game screen, a screenshot or a printed chart: a real limit for text-only and
screen-reader use. Either way you make the choice yourself.

**Other limits:** pictures (leader portraits, ships, planets) are named but not described, the council-ruling
ending scene is named without its words, and a few small screen details are not passed on.
INTERFACE-DESIGN.md lists them under "Known gaps".

## Quick check without the game

    export PYTHONDONTWRITEBYTECODE=1
    python3 tests/check_copy_answer_never_logged.py
    python3 tests/check_chart_reader.py
    python3 tests/check_version_guard.py
    python3 tests/scan_for_answer_like.py

## Credits

By the MOO: In Words team:

Built by Claude. Reviewed by Nova. Outside review by Gemini and GPT.
