<!-- SPDX-License-Identifier: MIT -->
# How the text interface works

## The seam

Master of Orion runs as two DOS programs: ORION.EXE (start-up, new game, loading) and STARMAP.EXE (the game
itself). Almost every screen in both waits for input in one shared routine. Each screen first fills a table of
input fields (buttons, sliders, list rows and so on), then calls that routine, which loops until a field is
clicked or a key pressed and returns the field's number. The screen then acts on that number.

That routine is the seam. The hook in DOSBox watches a few instruction addresses inside it:

- the decision point, where the routine has polled input and is about to decide whether to return;
- the common tail, where it returns its answer.

At the decision point the hook logs the screen's field table (positions and kinds only) and reads the next
line of its command file. To answer, it writes the return value into the register the routine returns in and
jumps the routine to its own tail, so the screen gets exactly what a click would have given it. For boxed fields
it also moves the game's pointer to the box centre, because a few screens act on the field under the pointer
rather than on the returned number. Radio buttons are pressed as a real click, because one screen only accepts
them through its own click handling.

Three kinds of input do not pass through the shared routine, and the hook handles each where it starts:

- the "press any key" wait: the hook presses space as a keyboard would (CONT);
- the text editor used for names (colonies, leader, home world, save slots): the hook types the name as key
  presses, after one backspace to clear the offered text (TEXT), or presses Escape to keep it;
- the start-up program's own name editor, handled the same way.

Nothing in the game's files or code is changed. The hook finds its addresses by program name when DOS loads
each program, and recognises two particular screens (the copy-protection question and the star map) by
comparing the bytes before the return address with the program file on disk. The addresses fit one version
of the game only, so the launcher checks both program files by MD5 hash before it starts DOSBox and refuses
any other version.

The front end (frontend/moo1text.py) asks the hook for a memory export (DUMP), reads what the current screen
shows from it, prints a snapshot and a numbered list of actions, and sends the chosen action back as a hook
command. It tells screens apart by the routine that called the input wait, found by walking the stack, and
looks that routine up in a small built-in table of the 59 screen routines it knows (start offset and size in
the program). Labels are written by us; game text is passed on only where the screen itself prints it (for example a
ship design's name, a diplomatic offer, the words of a help page, an event news item or a colony notice, and the
race descriptions on the new-game race list), and only at run time. Lines carrying such words start with "  |",
are never written to any log, and are left out when MOO_NO_GAMETEXT=1 is set.

## The field table

Each program keeps a count and a far pointer to the table in its data segment:

| Program | Count (data offset) | Table pointer (data offset) |
| --- | --- | --- |
| STARMAP.EXE | 0xec68 | 0xec6e |
| ORION.EXE | 0x9b60 | 0x9b66 |

Entry 0 is unused; fields are 1 to count-1. Each entry is 0x26 bytes:

| Offset | Size | Meaning |
| --- | --- | --- |
| +0x00, +0x02 | word, word | left and top of the box (320 x 200 screen) |
| +0x04, +0x06 | word, word | right and bottom of the box |
| +0x08 | word | kind (below) |
| +0x12 | word | enabled flag (list rows) |
| +0x16 | word | slider minimum; for kind 9 the value it returns |
| +0x18 | word | slider maximum; value written by kinds 9 and 10; grid cell width |
| +0x1a | word | offset of the variable a toggle, value button or list row writes; grid cell height; slider value segment |
| +0x1c, +0x1e | word, word | offsets of the grid's x and y variables |
| +0x22 | word | slider value offset |
| +0x24 | byte | hotkey |

A box at 500,500 is the game's marker for a field with no box on screen (keyboard only).

| Kind | What it is | How the hook answers |
| --- | --- | --- |
| 0 | button | returns its number |
| 1 | toggle | flips its variable, returns its number |
| 2 | set-on box | sets its variable to 1, returns its number |
| 3 | radio button | a real click at its centre |
| 4 | text field | refused (names go through the editor instead) |
| 5 | hotspot | returns its number |
| 6 | slider | SLIDER i v: writes v, clamped to its range |
| 7 | hot area or key | returns its number; keyboard-only ones are refused except two ordinary star-map keys |
| 8 | hidden typed word | always refused (deny-list) |
| 9 | value button | writes its value, returns the value |
| 10 | list row | refused when disabled; otherwise writes its value and returns its number |
| 11 | grid | GRID i x y: writes the cell, returns its number |

The routine returns -1 for Escape and, on most screens, for a right click.

## What the text shows (fairness allowlist)

The rule is: the text tells a player what the screens would tell them, at the same moment, and no more. The
front end reads a raw memory export, so the limit is kept in its code, field by field. It prints:

- the turn, number of stars and empires, and the selected star;
- your own colonies: population, factories, spending sliders and locks, what each builds;
- your own ship designs and fleets;
- every star's position, whether it is explored, and whether it is in reach;
- for explored stars, what the planet panel shows: class, maximum population, one mineral or growth note;
- for rival colonies, only what the map panel shows: owner, population and bases, using the game's last-seen
  values unless the star is being scanned now; nothing for stars you have not explored;
- rival fleets only where the map shows them, as actions for stars in the current map view;
- research spending, and the choices and figures each other screen shows.

Fixed during testing: numbers printed for unexplored rival stars (they were zeros, but the screen shows
none), factory counts for rival stars (the map panel does not show them), live values for stars not scanned
now (the screen shows last-seen values), and the hook accepting keyboard-only hidden fields.

## Known gaps

Every screen that came up in two games was compared with the game's own picture. The text now
carries what the picture shows, except for these, where the text shows less than the screen:

- Pictures are named, not described: leader portraits, ship pictures and planet pictures.
- The relations marker on the races page is given as a band word, not its exact position.
- The ending scene after accepting a council ruling for another empire is named, but its words are not
  passed on. The ending scene for a lost game has no words; it is named as such.
- Once in a full game, the first view of a new-technology message right after a technology trade came out
  with an empty game-text block; looking again (`moo show`) gave the words. It did not happen again when
  the same kind of trade was repeated from a saved game, and its cause is not known.
- A rival transport in flight: its turns left are not computed (the panel shows them only with a scanner).
- Sending troops toward an ally: the panel's warning about it is not shown.
- The design list does not show the shots-per-battle mark beside missile weapons.
- The notice that your fleet was lost after being cut off from supply is recognised and shows the game's
  words, but has not yet been compared with the game's own picture.
- Copy check: the pictured ship is named only from the player's own chart file (ReferenceCard.pdf in the
  game folder, as the GOG release ships it), read at run time by matching the game's picture against the
  chart's pictures. Without that file, or when no chart picture matches clearly (for example when the mouse
  pointer sits over the game's picture), the ship is left unnamed. Some of the game's ship names are spelled
  a little differently on the chart; the front end matches them loosely and names no choice when two are
  close. Tested on real copy checks from the game against one copy of the GOG chart file; other scans or
  printings of the chart are untested.

## How far the fairness rule was tested

The fairness rule is tested, with gaps. A whole game was played through the text alone, from turn 1
to past turn 400, with every screen that came up checked against the game's own screen, and then
the situations that game had not reached were tried from saved games. These situations still did
not come up, so the text shown for them has not been checked at runtime:

- the endings: a win, a loss, our own win at the council, and the other endings the game has;
- a shot fired by hand in space combat that visibly hits (in every fight tried, the rival left first);
- an accepted alliance or pact, and then breaking our own treaty;
- the fleet list with six or more fleets, where it pages;
- refusing a proposal that a computer empire makes on its own;
- war declared on us in an audience.

None of these was forced by editing a save or memory. Until each has been seen, treat the text on
those screens as unchecked.

## What the interface refuses (cheat deny-list)

- **Hidden typed words (kind 8).** The game has words that, typed on the star map, change the game (for example
  revealing the whole map). The hook refuses every kind 8 field and the front end never offers one.
- **Keyboard-only fields.** Fields with no box on screen are refused, except two ordinary star-map keys that a
  player can see on the screen's own buttons, recognised by their key and by being the only such field with
  that key. A hidden key that saves straight into the automatic-save slot is refused like the rest.
- **Text fields by number (kind 4)** and **disabled list rows**.
- **Any answer that does not match the field's kind.**
- **The copy-protection question.** It is shown to the player, who answers it from the game's printed material.
  While it is up the hook takes only the SECRET command, which reads the player's choice from a one-line side
  file and deletes it; every other answer, click or key is refused without being echoed, and the log writes
  "withheld" instead of the answer. The player supplies the choice and the hook passes it to the game as the answer; the interface holds no
  answers. When the player's own chart file is in the game folder, the front end reads it
  while the question is up and gives the name the chart prints beside the matching picture (see Known gaps);
  the set holds no names, the chart's contents are never stored or logged, and the choice still goes only
  through SECRET. Without the chart file, answering needs a view of the game screen, a screenshot or a
  printed chart.

The deny-list was checked by sending each refused kind of answer by hand and seeing the hook refuse it and the
game state stay the same.
