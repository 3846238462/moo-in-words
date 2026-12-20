#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check the launcher's version guard without the game or DOSBox.

The hook acts at fixed addresses, so the launcher must refuse any copy of the game whose two
program files do not have the expected MD5 hashes, and it must refuse before it creates or
changes anything. It must also refuse a run folder that is, lies inside or holds the game folder,
because the run folder is deleted on every start. This test uses made-up program files only. Exit status 0 means all checks
passed; any failure prints FAIL lines and exits 1.

  python3 tests/check_version_guard.py
"""
import hashlib, importlib.util, io, os, sys, tempfile, contextlib

TOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILS = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILS.append(what)


def load(game, home):
    os.environ.update(MOO_GAME=game, MOO_DOSBOX="/bin/true", HOME=home)
    os.environ.pop("MOOHOOK_SECRET", None)
    spec = importlib.util.spec_from_file_location("launcher_under_test", os.path.join(TOP, "frontend", "moorun.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    m.subprocess.run = m.subprocess.Popen = lambda *a, **k: None   # never start or stop anything
    return m


def tree(root):
    out = []
    for d, ds, fs in os.walk(root):
        for f in ds + fs:
            p = os.path.join(d, f)
            out.append((os.path.relpath(p, root), open(p, "rb").read() if os.path.isfile(p) else None))
    return sorted(out, key=lambda x: x[0])


def write(folder, files):
    os.makedirs(folder)
    for n, b in files.items():
        open(os.path.join(folder, n), "wb").write(b)


def main():
    t = tempfile.mkdtemp(prefix="guardcheck-")
    home = os.path.join(t, "home"); os.makedirs(home)
    orion, starmap = b"made-up orion program", b"made-up starmap program"
    good = {"ORION.EXE": hashlib.md5(orion).hexdigest(), "STARMAP.EXE": hashlib.md5(starmap).hexdigest()}
    write(os.path.join(t, "wrong"), {"ORION.EXE": orion, "STARMAP.EXE": starmap + b"!"})
    write(os.path.join(t, "missing"), {"ORION.EXE": orion})
    write(os.path.join(t, "right"), {"ORION.EXE": orion, "STARMAP.EXE": starmap, "OTHER.DAT": b"x"})
    old = os.path.join(t, "oldrun"); os.makedirs(old); open(os.path.join(old, "keep"), "w").write("keep")

    m = load(os.path.join(t, "right"), home)
    check(len(m.EXPECT) == 2 and all(len(v) == 32 for v in m.EXPECT.values()),
          "the launcher names the supported version by two MD5 hashes")
    check(good != m.EXPECT, "the made-up files do not match the supported version")
    out = io.StringIO()
    with contextlib.redirect_stderr(out):
        try:
            m.start(os.path.join(t, "newrun")); refused = None
        except SystemExit as e:
            refused = str(e)
    check(refused and refused.startswith("refused:") and "nothing was created or changed" in refused,
          "a copy that is not the supported version is refused with a clear message")

    for case, needle in (("wrong", "has MD5"), ("missing", "not found")):
        m = load(os.path.join(t, case), home)
        m.EXPECT = dict(good)
        for rd in (os.path.join(t, "newrun"), old):
            before = tree(t)
            try:
                m.start(rd); msg = None
            except SystemExit as e:
                msg = str(e)
            check(bool(msg) and msg.startswith("refused:") and needle in msg
                  and "nothing was created or changed" in msg,
                  "%s program file, run folder %s: refused with a clear message" % (case, os.path.basename(rd)))
            check(tree(t) == before, "%s program file, run folder %s: nothing was created or changed"
                  % (case, os.path.basename(rd)))
            check(not os.path.exists(os.path.join(home, ".moohook")),
                  "%s program file: no secret-answer folder was made" % case)

    game = os.path.join(t, "right")
    for label, rd in (("the game folder itself", game), ("inside the game folder", os.path.join(game, "run")),
                      ("holding the game folder", t)):
        m = load(game, home)
        m.EXPECT = dict(good)
        before = tree(t)
        try:
            m.start(rd); msg = None
        except SystemExit as e:
            msg = str(e)
        check(bool(msg) and msg.startswith("refused:") and "overlaps" in msg
              and "nothing was created or changed" in msg, "run folder %s: refused with a clear message" % label)
        check(tree(t) == before, "run folder %s: nothing was created or changed" % label)

    m = load(game, home)
    m.EXPECT = dict(good)
    m.start(os.path.join(t, "newrun"))
    check(os.path.isfile(os.path.join(t, "newrun", "c", "STARMAP.EXE")), "the matching version starts and its run folder is made")
    check(open(os.path.join(t, "right", "STARMAP.EXE"), "rb").read() == starmap, "the original game folder is unchanged")


if __name__ == "__main__":
    main()
    if FAILS:
        print("\nFAILED: %d check(s). The launcher could run on a version it does not support." % len(FAILS))
        sys.exit(1)
    print("\nall checks passed")
