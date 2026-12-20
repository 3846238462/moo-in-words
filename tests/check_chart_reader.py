#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check the copy-check chart reader's behaviour without the game or a chart.

Runs without the game, DOSBox, the hook or any ship chart, so it checks only what can be checked from
here; it cannot check that names are read correctly from a real chart. Exit status 0 means every check
passed; any failure prints FAIL lines and exits 1.

1. With no chart file in the game folder, the copy check's text says the ship is not named, no
   screenshot is asked for, and nothing is written to the command file or the session log.
2. MOO_CHART pointing at a missing file counts as no chart.
3. The picture readers decode a small palette PNG and a P6 picture the way the reader needs.
4. The front end's source holds no list of ship names: the chart reader's only source of names is the
   player's own file.
5. Matching by shape as well as colour, on made-up rectangles (geometry only, nothing from any chart):
   when several chart pictures have the same colours once scaled to the game picture's size, the one whose
   width and height scale by the same factor wins, while with the shape term switched off the same case is
   refused as a tie; pictures of equal shape still go by colour; and the reader still refuses when nothing
   is clearly ahead or nothing is close.

  python3 tests/check_chart_reader.py
"""
import importlib.util, os, re, struct, sys, tempfile, zlib

TOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILS = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILS.append(what)


def load(run, game):
    os.environ.update(MOO_RUN=run, MOO_GAME=game)
    os.environ.pop("MOO_CHART", None)
    sys.path.insert(0, os.path.join(TOP, "frontend"))
    spec = importlib.util.spec_from_file_location("fe_chart_test", os.path.join(TOP, "frontend", "moo1text.py"))
    fe = importlib.util.module_from_spec(spec); spec.loader.exec_module(fe)
    return fe


def png(w, h, pal, rows):
    raw = b"".join(b"\x00" + bytes(r) for r in rows)
    chunk = lambda t, c: struct.pack(">I", len(c)) + t + c + struct.pack(">I", zlib.crc32(t + c) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 3, 0, 0, 0))
            + chunk(b"PLTE", b"".join(bytes(p) for p in pal)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def block(w, h, rgb):
    """A made-up picture: a w x h rectangle of one colour, as (w, h, pixels)."""
    return (w, h, [rgb] * (w * h))


def shape_checks(fe):
    grey, other = (180, 180, 180), (100, 140, 180)
    game = block(12, 8, grey)
    # three chart pictures of the same colour; scale factors (width, height) about 2.0/2.1, 3.0/4.6 and 2.6/3.5,
    # the shape of the case where the colour comparison alone could not choose
    cells = [("first", block(24, 17, grey)), ("second", block(36, 37, grey)), ("third", block(31, 28, grey))]
    check(fe.chart_match(cells, game) == "first", "of three same-colour pictures, the one of the same shape is named")
    keep = fe.CHART_SHAPE
    fe.CHART_SHAPE = 0
    check(fe.chart_match(cells, game) is None, "with the shape term switched off the same case is refused as a tie")
    fe.CHART_SHAPE = keep
    check(abs(fe.chart_score(block(24, 16, grey), game)) < 1e-9, "a picture of the same shape and colour scores 0")
    same = [("first", block(24, 16, grey)), ("second", block(36, 24, other))]
    check(fe.chart_match(same, game) == "first", "pictures of the same shape still go by colour")
    tie = [("first", block(24, 16, grey)), ("second", block(36, 24, grey))]
    check(fe.chart_match(tie, game) is None, "two pictures equally like the game's are refused")
    far = [("first", block(24, 16, (255, 0, 0))), ("second", block(24, 33, (0, 0, 255)))]
    check(fe.chart_match(far, game) is None, "nothing close enough is refused")


def main():
    tmp = tempfile.mkdtemp(prefix="chartcheck-")
    run, game = os.path.join(tmp, "run"), os.path.join(tmp, "game")
    os.makedirs(run); os.makedirs(game)
    for f in ("cmd.txt", "session.log", "hook.log"):
        open(os.path.join(run, f), "w").close()
    fe = load(run, game)
    sent = []
    fe.send = lambda lines: sent.extend(lines)
    found, words = fe.chart_identify(["a", "b", "c", "d", "e", "f", "g", "h"])
    check(found is None, "with no chart file nothing is named")
    check(any("not named" in w for w in words), "the text says the ship is not named")
    check(sent == [], "no screenshot is asked for without a chart")
    check(open(os.path.join(run, "cmd.txt")).read() == "" and open(os.path.join(run, "session.log")).read() == "",
          "nothing is written to cmd.txt or session.log")
    os.environ["MOO_CHART"] = os.path.join(tmp, "nowhere.pdf")
    check(fe.chart_path() is None, "MOO_CHART naming a missing file counts as no chart")
    os.environ.pop("MOO_CHART")
    p = os.path.join(tmp, "t.png")
    open(p, "wb").write(png(3, 2, [(0, 0, 0), (200, 100, 50)], [[0, 1, 0], [1, 1, 0]]))
    w, h, px = fe._png(p)
    check((w, h) == (3, 2) and px[1] == (200, 100, 50) and px[2] == (0, 0, 0), "the PNG reader decodes a palette picture")
    q = os.path.join(tmp, "t.ppm")
    open(q, "wb").write(b"P6\n# test\n2 1\n255\n" + bytes([1, 2, 3, 250, 251, 252]))
    check(fe._ppm(q) == (2, 1, [(1, 2, 3), (250, 251, 252)]), "the P6 reader decodes a picture")
    sp = fe._sprite(3, px, (0, 0, 3, 2))
    check(sp is not None and sp[:2] == (2, 2), "the picture finder bounds what is not near-black")
    shape_checks(fe)
    src = open(os.path.join(TOP, "frontend", "moo1text.py")).read()
    block = src[src.index("# ---------------------------------------------------------------- the player's own ship chart"):
                src.index("def screen_copycheck(")]
    strings = re.findall(r'"([^"\n]*)"', block)
    check(not any(re.fullmatch(r"[A-Z][a-z]+(?: [A-Z][a-z]+)?", s) for s in strings),
          "the chart reader's code holds no name-like word list")
    if FAILS:
        print("\nFAILED: %d check(s)." % len(FAILS)); sys.exit(1)
    print("\nall checks passed")


if __name__ == "__main__":
    main()
