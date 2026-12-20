<!-- SPDX-License-Identifier: MIT -->
# Testing

## Checks anyone can run without the game

| Check | What it shows | Result for this set |
| --- | --- | --- |
| tests/check_copy_answer_never_logged.py | The front end, run against a fake copy-check screen, puts the player's choice only in the one-line side file (mode 600, removed after use), and never in cmd.txt, session.log, hook.log or printed output. In the hook's source, the SECRET handler logs no value, and both return-logging points log "withheld" while the copy check is up. Fails with exit status 1 if not. | all 22 checks pass |
| tests/check_chart_reader.py | With no chart file nothing is named, no screenshot is asked for and nothing is written to cmd.txt or session.log; a missing MOO_CHART file counts as none; the picture readers decode test pictures; on made-up rectangles (no chart content), a chart picture of the same shape as the game's wins over same-coloured pictures of other shapes, while two equal matches or no close match are still refused; the reader's code holds no name list. | all checks pass |
| tests/check_version_guard.py | With program files of another version, or one missing, or a run folder that is, lies inside or holds the game folder, the launcher stops with a clear message and creates or changes nothing (no run folder, no answer folder, an earlier run folder untouched); a matching version starts. | all checks pass |
| tests/scan_for_answer_like.py | No line in the set passes an answer, and no answer file, save, log, dump, picture, archive, program or other binary file is present. | no failures; the lines it shows for a person to look at are code, test or document lines that mention the copy check (the copy-check routine's address and length, and the tests' own wording), none an answer |

## Checks run for this version of the set

| Test | Result |
| --- | --- |
| Patch applied to the DOSBox 0.74-3 source release (SHA-256 checked) | applied cleanly; the created src/cpu/moohook.h is identical to dosbox/moohook.h |
| Hook source compared with the version built and run in the earlier tests, comments removed by the compiler's preprocessor | identical: only comments changed |
| Screen naming with the built-in table of 59 screen routines, against the earlier full map of the two programs | for the 58 routines of the previous version: the same screen name, or none, at every address inside the code of both programs (630,153 addresses), and the earlier table of 54 routines had passed the same check over every segment and offset (12,582,912 addresses); the added routine (the ending scene for a lost game) starts and ends where the function map says, holds the wait address seen in play, and overlaps no other entry |
| The MZ reader, rewritten in our own terms, against the earlier version | the same layout for both game programs and two other programs from the same install, and the same accept or refuse result on 1,200 damaged copies |
| Screen recognition through both versions on 40,000 random return addresses | the same result every time |

## Runtime replay by the reviewer

On December 18, 2026, the reviewer, Nova, replayed a new game on their own machine: the previous version's front
end, unmodified, driven by the walkthrough in BUILD-AND-RUN.md section 3, against a DOSBox 0.74-3 binary built
from this patch's hook (its moohook.h differs from this set's only in comment text). From nothing: opening
pictures, main menu, settings, a race and banner colour chosen, leader and home-world names typed, the turn 1
star map, end of turn, the turn 2 star map, with population and factories growing as the game's own turn
would grow them. The first turn's stack of any-key messages needed several "continue" picks before the star
map came up; the walkthrough now says so. Since that replay, the front end gained the screen-by-screen
comparison work and the chart reader described below; the hook is unchanged.

## Checks run for this release candidate

| Test | Result |
| --- | --- |
| Build from the DOSBox 0.74-3 source release (SHA-256 checked) with this patch, on Ubuntu 24.04 | built without errors; the created src/cpu/moohook.h is identical to dosbox/moohook.h |
| The star-map text for seven saved games, turns 25 to 400, against the previous front end, whose screens had each been checked against the game's own pictures | identical |
| The same seven games with MOO_NO_GAMETEXT=1 | no game-text lines |
| A play stretch through the text only, on this front end and the freshly built binary: turns 150 to 155 and 200 to 236 of two saved games | High Council, new ships, a monster combat, new technology messages and questions, research choices, a refused audience, a bombardment report and copy checks all came up and matched screenshots of the game |
| Game menu sound setting | read and changed through the text; matched the game's own picture |
| The copy-check chart reader, on five real copy checks from five play runs, against one copy of the GOG chart file | the chart picture it matched was the game's picture every time, with a clear lead over the next best |
| The copy check live, through `moo show` | with no chart file: the ship left unnamed and no screenshot taken; with the chart file in the game folder: the pictured ship and its choice named; the choice then answered through the side file, and the game went on to the next turn; no log held a ship name, and the reader's screenshot was deleted after use |
| The chart reader with the shape term, on 11 copy checks from replays of saved games past turn 175 | 6 named and 5 left unnamed; each named picture was the game's picture, judged by eye from the pictures side by side (the game in this version goes on after any answer, so its going on proves nothing); in the two unnamed cases whose pictures were kept, the right chart picture was the closest, but not by the margin the reader needs; on every kept picture the reader picked the same chart picture with and without the shape term |
| The ending scene for a lost game | named from the game's own code bytes at the wait address seen in play; not seen again live: five replays from the turn-250 save of the game where it first came up ran to turns 269 to 305 without reaching it |
| The home-world name, in new games through the text | 11 narrow letters kept whole and 6 letters kept whole, with no extra line; 8 wide letters cut to 7 by the game, and the text said so; the leader-name and colony-name prompts unchanged |
| `moo show`, `do`, `pick`, `save` and moo1text.py with MOO_RUN naming a folder that does not exist | one plain sentence and exit status 1, no traceback |
| A technology trade in an audience from a saved game, repeated after the full game where the new-technology message once came out empty at first | the message's words came out in full the first time |
| Saved games used in every run | copies only; the originals were unchanged |

## Tested earlier, on the previous version of this set (same hook code)

- Build from the patched source with --disable-dynamic-x86 --disable-dynrec on Ubuntu 24.04 with GCC 13: no errors.
- A freshly built binary with the front end and wrapper: opening pictures, main menu, continue, star map,
  end of turn, the next star map; a save through the game's own save screen, kept with `moo keep` (a second
  keep refused to replace the file); a start with no save reaching a main menu that offers a new game.
- A game played from turn 1 to past turn 400 (no ending was reached), through the text only, by a scripted player that reads only the
  printed text and numbered actions: turn flow, colony spending, building, research, sending fleets, 45 space
  combats, colony naming, diplomacy and the High Council, saves and reloads.
- Fairness checks against the game's own screens, with the leaks listed in INTERFACE-DESIGN.md fixed.
- Deny-list refusals for hidden typed words, keyboard-only fields and text fields, with the game state unchanged.
- The copy-protection question answered by the player through the side file, with every log checked to hold
  "withheld" and no answer.
- The original save files unchanged after every run.

## Not tested

- Any system other than Linux on x86-64.
- Any other version of the game, and any DOSBox other than 0.74-3.
- The chart reader with any other scan or printing of the ship chart, and with the mouse pointer over the
  game's picture (it should then leave the ship unnamed).
- The situations listed under "How far the fairness rule was tested" in INTERFACE-DESIGN.md.
