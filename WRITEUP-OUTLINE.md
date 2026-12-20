<!-- SPDX-License-Identifier: MIT -->
# Draft outline: playing Master of Orion as text

Working title: "Playing a 1993 strategy game as text, without changing the game"

1. **Why.** A turn-based 4X game is mostly decisions over numbers. As text it can be played by a screen-reader
   user, from a terminal, or by a program, while the game itself still runs every rule.
2. **The constraint.** Use the real game, unchanged. No patched executables, no reimplementation, no edited saves.
   Show the player only what the screens show, and give no shortcut a player at the screen would not have.
3. **Finding the seam.** One shared input routine behind almost every screen; each screen describes its inputs as a
   field table first. Why that makes a general interface possible instead of one per screen.
4. **The hook.** A few watched addresses in DOSBox's normal core; answering through the routine's own return path;
   moving the pointer because some screens read it; real clicks for radio buttons; the any-key wait and the name
   editor handled separately. About 600 lines of C++.
5. **The front end.** Memory export on request, screen recognition by calling routine, a snapshot built from an
   allowlist, numbered actions with plain labels. A tiny wrapper (start, show, do, pick, save, keep, stop).
6. **Fairness.** The allowlist, the leaks found and fixed (unexplored stars, factories, live versus last-seen
   values, keyboard-only fields), and the gaps left on purpose.
7. **Cheats and copy protection.** The deny-list for hidden typed words and keyboard-only fields. The player supplies
   the copy question's choice and the hook passes it to the game; what the test checks about keeping it out of the
   logs, and what is outside the tool (shell history). With the player's own chart file
   (ReferenceCard.pdf in the GOG release) the front end reads the chart at run time, matches the game's
   picture to the chart's and passes on the chart's name; the set holds no names. Without that file, answering
   needs a view of the screen: a limit for text-only use.
8. **Testing it by playing.** A game played from turn 1 to past turn 400 (no ending reached) through the text only, by a scripted player that
   reads only the text. What it found: three interface faults, no fairness leak, a council that never decided.
   What stayed untested (the list in INTERFACE-DESIGN.md: endings, a hand-fired hit, treaties made and broken,
   fleet-list paging, refusing a computer empire's proposal, war declared on us in an audience).
9. **Speed.** Where the time goes: about a third of a simple turn is the game, the rest is polling and exports.
10. **Limits.** One version of the game; Linux build only tested; random state not in saves, so reloads differ;
    pictures named but not described; screens never reached in testing.
11. **What next.** Possible directions only, none built: a screen-reader friendly mode, a cleaner command protocol
    for programs, two players taking turns through the same interface.
12. **Get it.** Build steps; your own copy needed (ownership is the user's responsibility; the launcher checks the version by hash),
    with no download offered;
    licences (GPL-2.0-or-later for the DOSBox patch, MIT for the front end, the two kept apart); not affiliated
    with the game's owners or the DOSBox project.

Facts to check against the final code before writing: field counts, line counts, timings, turn numbers.

## Credit line

As at the foot of README.md:

## Credits

By the MOO: In Words team:

Built by Claude. Reviewed by Nova. Outside review by Gemini and GPT.
