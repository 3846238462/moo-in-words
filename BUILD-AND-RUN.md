<!-- SPDX-License-Identifier: MIT -->
# Build the hooked DOSBox and play Master of Orion as text

MOO: In Words is an independent tool for Master of Orion (1993). It is not affiliated with, endorsed by
or connected to the owners or publishers of the game, or to the DOSBox project.

This guide starts from nothing and was followed end to end on Ubuntu 24.04 (see TESTING.md). You
need your own copy of the game, and owning it legitimately is your responsibility; nothing from the game
is in this set and none is offered.

## 1. Check your copy of the game

Put the installed game in a folder of its own, for example `./game`. One version is supported,
named here by hash only:

    md5sum game/ORION.EXE game/STARMAP.EXE
    b3d04fca9a7714bd92178b98c0119bc0  game/ORION.EXE
    fb27ca6143eb9eee185b6a89b24b3b7a  game/STARMAP.EXE

The hashes check the version only, not where a copy came from. If yours differ, stop here: the hook acts at fixed addresses and would answer the wrong code. The
launcher (`frontend/moorun.py`, used by `moo start`) checks both hashes before it does anything else.
On any other version, or with a program file missing, it stops with a message such as

    refused: STARMAP.EXE has MD5 ..., but this interface supports only MD5 fb27ca6143eb9eee185b6a89b24b3b7a; nothing was created or changed

and creates or changes nothing: no run folder, no answer folder, and an earlier run folder of the
same name is left as it was. The game folder is only ever read; each run works on a copy. The hook
itself knows the programs only by file name, so always start through `moo start`: starting the
hooked DOSBox by hand skips this check.

## 2. Build DOSBox 0.74-3 with the hook

The patch is for the DOSBox 0.74-3 source release and nothing else; check the download's SHA-256
below before you build. Newer DOSBox forks (such as DOSBox Staging or DOSBox-X) are untested and are
future work.

On Debian or Ubuntu:

    sudo apt-get install build-essential libsdl1.2-dev libsdl-net1.2-dev \
        libsdl-sound1.2-dev libpng-dev libasound2-dev
    curl -LO https://sourceforge.net/projects/dosbox/files/dosbox/0.74-3/dosbox-0.74-3.tar.gz
    sha256sum dosbox-0.74-3.tar.gz    # c0d13dd7ed2ed363b68de615475781e891cd582e8162b5c3669137502222260a
    tar xzf dosbox-0.74-3.tar.gz && cd dosbox-0.74-3
    patch -p1 < ../dosbox/dosbox-0.74-3-moohook.diff      # also creates src/cpu/moohook.h
    ./configure --disable-dynamic-x86 --disable-dynrec
    make -j4
    cd .. && export MOO_DOSBOX=$PWD/dosbox-0.74-3/src/dosbox   # back to the top of this set

The binary is `src/dosbox`. The last line takes you back to the top of this set and points `MOO_DOSBOX` at
the binary; in a new shell, set `MOO_DOSBOX` again, or put the binary on your PATH as `dosbox-moohook`.
The recompiling cores are turned off because the hook lives in the normal core; `dosbox/dosbox.conf` also sets `core=normal`.

The patch touches four DOSBox files and adds one:

| File | Change |
| --- | --- |
| src/cpu/core_normal.cpp | includes moohook.h and calls the hook at each instruction fetch |
| src/dos/dos_execute.cpp | tells the hook which program was loaded and where |
| src/ints/mouse.cpp | lets the hook place the pointer and press buttons as a real mouse would |
| src/hardware/hardware.cpp | lets the hook ask for a screenshot (SHOT command) |
| src/cpu/moohook.h | the hook (new file) |

## 3. A first game: start a new game and check these screens

From the top of this set, with the game in `./game`:

    export MOO_GAME=$PWD/game MOO_RUN=$PWD/run
    frontend/moo start

Then step through with `frontend/moo show` (the screen as text, with numbered actions) and
`frontend/moo pick "text"` (take the action whose label is, or contains, that text). Check that each
screen's heading line and actions match:

1. **opening pictures (start-up)**: an action "skip the opening pictures". Pick it.
2. **main menu**: actions "start a new game" and "quit to DOS" ("continue the last game" and "load a
   saved game" appear only when the run has saves). Pick "start a new game".
3. **new-game settings**: "step the ... on by one" actions for each setting and "accept these settings
   and go on to choose a race (OK)". Pick that.
4. **new-game pick list**: "choose race N in the list" rows, then the same for the banner colour. Pick one
   of each with `moo do N`.
5. **new game: type your leader name**, then **new game: type your home world name**: text entry.
   Type a name with `moo do 1 NAME`.
6. The first turn opens with a stack of the game's notes pages that each wait for a key. Each shows with the
   heading "The game's notes page is up (help page; any key goes on)" (other messages of this kind read "A
   message is up that waits for any key") and an action "continue (press a key)"; pick it as often as needed
   until the star map comes up. This can take several picks and is not a sign of being stuck.
7. **star map**, turn 1: a snapshot of your home star and an action "end the turn".
8. Pick "end the turn": the turn plays, any reports come up as their own screens, and the star map
   comes back at turn 2.

If a heading reads "unrecognised screen", or the turn does not move on, stop with `frontend/moo stop`
and check the game version (section 1) and the build (section 2).

## 4. Play

From the top of this set, with the game in `./game` (or `MOO_GAME` pointing at it):

    export MOO_GAME=$PWD/game MOO_RUN=$PWD/run
    frontend/moo start                 # new run folder, game as installed
    frontend/moo show                  # the screen as text, with numbered actions
    frontend/moo do 1                  # take action 1
    frontend/moo pick "start a new game"

**Warning: `moo start` deletes the run folder `$MOO_RUN` if it already exists, with everything in it,
including any saves you have not copied out with `moo keep`.** It then copies
the game into `$MOO_RUN/c` and starts DOSBox with no window and no sound, and waits a few seconds. Then:

1. The opening pictures come up: take "skip the opening pictures".
2. The main menu offers a new game (and "continue the last game" when the run has a save in slot 7).
3. A new game goes through the settings, race, banner, leader name and home-world name screens. Names are
   typed with `moo do N NAME` (1 to 11 letters, digits, spaces, '-' or '.'). The home-world box is narrow:
   the game keeps only as much of the name as fits it, and the text says so when it cuts one.
4. On the star map, "end the turn" plays the turn. Reports and messages between turns each come up as their
   own screen with their own actions.

Every screen shows its own actions; `moo pick "text"` takes the action whose label is, or else contains,
that text. Values and grid cells go after the number: `moo do 7 40` sets a slider to 40, `moo do 12 3 5`
picks grid cell 3,5.

### Saving and going back to a save

    frontend/moo save 3 MYGAME                 # the game's own save screen, slot 3, name MYGAME
    frontend/moo keep 3 ./saves turn050        # copies SAVE3.GAM and CONFIG.MOO, unchanged, to ./saves
    frontend/moo start ./saves/turn050.GAM     # later: new run folder with that save as slot 7
    frontend/moo pick "skip the opening pictures"
    frontend/moo pick "continue the last game"

`moo save` starts from the star map: run it when `moo show` shows the star map, and it stops with one
sentence, saving nothing, if the game is on another screen. `keep` never replaces a file. Saves stay the
game's own files; nothing edits them. Two things about the game itself: loading any slot also rewrites
slot 7 (its automatic save), and the random number state is not in the save, so the same turn can play
out differently after a reload.

### Stopping

    frontend/moo stop

## 5. The game's copy-protection question

**If your game folder has the ship chart file, the question can be answered from the text.** The GOG release
of the game puts the chart in the game folder as ReferenceCard.pdf. With that file there, and pdftotext and
pdftoppm installed (`sudo apt-get install poppler-utils`), `moo show` on the question reads your chart and
prints the name your chart gives the pictured ship, and which choice that is. Set `MOO_CHART` to use a chart
file kept somewhere else. Nothing from the chart is stored or logged. Without the chart file the ship is not
named: you need to see the game screen, or a screenshot of it, or a printed chart. This is a real limit for
text-only and screen-reader use.

Now and then the game asks a question that you answer from the material printed with the game. The
interface shows it as "answer the copy check" with the choices listed by position. Read the question on the
game screen, or in a screenshot: `echo SHOT >> $MOO_RUN/cmd.txt` writes one to `$MOO_RUN/shots`, find the answer in
your own material (or take the name your chart file gives, as above), and take that action with the choice
number: `moo do N CHOICE`.

How it works: you supply the choice, and the hook passes it to the game as the answer, through the game's own
input wait. The front end writes the choice to a one-line side file (`MOOHOOK_SECRET`, default
`~/.moohook/secret`, mode 600), which the hook reads once and deletes. While the question is up the hook
refuses every other kind of answer and writes "withheld" in its log instead of the answer. The test in
section 9 checks that the choice does not reach the command file, the hook's log, the session log or the
front end's printed output. Your shell history and the list of running processes are outside the tool's
control, and `moo do N CHOICE` puts the choice on the command line, so clear your shell history if that
matters to you. The interface holds no answers.

## 6. Files in a run folder

| File | What it is |
| --- | --- |
| c/ | the copy of the game the run uses, including its saves |
| cmd.txt | commands the front end sent to the hook, one per line |
| hook.log | the hook's log: field positions and kinds, return codes and events; no game text |
| mem.dump | the latest raw memory export, rewritten on each DUMP; the front end reads it; never share it |
| fe-state.json | the numbered actions of the last screen |
| session.log | the action labels taken and commands sent |
| dosbox.out | DOSBox's own output |

## 7. Settings

| Variable | Default | Read by | Meaning |
| --- | --- | --- | --- |
| MOO_GAME | ./game | moorun.py, moo1text.py | installed game folder (read only) |
| MOO_RUN | ./run | moo, moo1text.py | run folder |
| MOO_DOSBOX | dosbox-moohook | moo, moorun.py | hooked DOSBox binary |
| MOO_CONF | dosbox/dosbox.conf | moorun.py | DOSBox configuration template |
| MOO_CHART | ReferenceCard.pdf in MOO_GAME | moo1text.py | your own ship chart file, read only while the copy-protection question is up |
| MOOHOOK_SECRET | ~/.moohook/secret | moorun.py, moo1text.py, the hook | copy-check side file; keep it outside every run folder |
| MOOHOOK_CMD, MOOHOOK_LOG, MOOHOOK_DUMP, MOOHOOK_EXE | set by moorun.py | the hook | command file, log, memory export, game folder |

The hook's full command list (ANS, SLIDER, GRID, ESC, NONE, DUMP, CONT, TEXT, SECRET, KEY, CLICK, MOVE,
SLEEP, SHOT, MARK, STATUS, QUIT) is at the top of `dosbox/moohook.h`. The front end sends these for you.

## 8. Speed

The test runs used `cycles=fixed 40000`. On the test machine a simple turn in a huge galaxy (turn 90) took a median of about
7 seconds from "end the turn" to the next star map, of which about 2 seconds were the game itself; most of
the rest is the front end's polling and memory exports.

## 9. Checks you can run without the game

These check what they say and no more: the first runs the front end against a fake copy-check screen
and reads the hook's source; it cannot see a real game or your shell.

    export PYTHONDONTWRITEBYTECODE=1                  # no Python cache files, which the scan would flag
    python3 tests/check_copy_answer_never_logged.py   # choice kept out of cmd.txt, logs and output; hook logs no value
    python3 tests/check_chart_reader.py               # no chart file: nothing named, no screenshot asked for
    python3 tests/check_version_guard.py              # wrong version or overlapping run folder refused
    python3 tests/scan_for_answer_like.py [FOLDER]    # nothing answer-like, no files that must not ship

Before you share a folder or commit anything, run the scan on it. `.gitignore` keeps answer files,
saves, logs and run folders out of commits, but `git add -f` overrides it, so the scan is the last check.
The scan is meant for the set's own tree: run against a working folder, it also flags the DOSBox build tree,
the game folder, the run folder and kept saves inside it.
