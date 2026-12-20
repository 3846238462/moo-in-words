#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check that a copy-check choice stays out of the command file, the logs and the printed output.

Runs without the game, DOSBox or the hook, so it checks the front end against a fake screen and the
hook by reading its source; it cannot see a real game, your shell history or the process list. Exit status 0 means every check passed; any failure
prints FAIL lines and exits 1, so it can gate a release or a commit.

1. Front end, by running it: the copy-check action is taken with a known choice against a fake
   screen. The choice must reach only the one-line side file (mode 600, removed after use), and
   must not appear in cmd.txt, session.log, hook.log or what the front end prints.
2. Hook, by reading its source: inside the SECRET handler no log call names the answer, and the
   two places that log a return value say "withheld" while the copy check is up.

  python3 tests/check_copy_answer_never_logged.py
"""
import contextlib, importlib.util, io, json, os, re, stat, sys, tempfile

TOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILS = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILS.append(what)


def front_end():
    tmp = tempfile.mkdtemp(prefix="answercheck-")
    run, secret = os.path.join(tmp, "run"), os.path.join(tmp, "private", "secret")
    os.makedirs(run); os.makedirs(os.path.dirname(secret), mode=0o700)
    os.environ.update(MOO_RUN=run, MOO_GAME=os.path.join(tmp, "game"), MOOHOOK_SECRET=secret)
    for f in ("cmd.txt", "hook.log", "session.log"):
        open(os.path.join(run, f), "w").close()
    sys.path.insert(0, os.path.join(TOP, "frontend"))
    spec = importlib.util.spec_from_file_location("fe_under_test", os.path.join(TOP, "frontend", "moo1text.py"))
    fe = importlib.util.module_from_spec(spec); spec.loader.exec_module(fe)

    # Four boxed choice buttons with field numbers that occur nowhere else in this test.
    numbers = [731, 732, 733, 734]
    pick = 3                                  # the player's choice: the third button, field 733
    fields = {n: dict(i=n, boxed=True, kind=0, x0=40 * k, y0=150) for k, n in enumerate(numbers)}
    seen = {}

    class FakeMem:
        seq = 1

    real_send = fe.send

    def send(lines):                          # see what the side file holds when the hook would read it
        if os.path.exists(secret):
            seen["content"] = open(secret).read()
            seen["mode"] = stat.S_IMODE(os.stat(secret).st_mode)
        real_send(lines)

    fe.request_dump = fe.settled_dump = lambda *a, **k: FakeMem()
    fe.fields = lambda mem: fields
    fe.render = lambda mem, save=True: "== (fake screen after the answer) =="
    fe.rejected_since = lambda n: []
    fe.send = send
    fe.time.sleep = lambda s: None
    json.dump(dict(seq=1, screen="copy check", turn=101,
                   acts=[dict(label="answer the copy check", cmd="SECRET", need="secret")]),
              open(os.path.join(run, "fe-state.json"), "w"))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        fe.main(["moo1text.py", "do", "1", str(pick)])

    answer = numbers[pick - 1]
    check(seen.get("content") == "ANS %d\n" % answer, "the side file held the choice when the hook was told to read it")
    check(seen.get("mode") == 0o600, "the side file was readable by its owner only (mode 600)")
    check(not os.path.exists(secret), "the side file was removed after use")
    cmd = open(os.path.join(run, "cmd.txt")).read()
    check(cmd.strip().splitlines() == ["SECRET"], "cmd.txt holds only the word SECRET")
    texts = {"cmd.txt": cmd, "hook.log": open(os.path.join(run, "hook.log")).read(),
             "printed output": out.getvalue()}
    texts["session.log"] = "\n".join(l[9:] for l in open(os.path.join(run, "session.log")).read().splitlines())
    for name, t in texts.items():
        check(not re.search(r"\b%d\b" % answer, t), "%s does not hold the chosen field number" % name)
        check(not re.search(r"\bANS\s+\d", t), "%s holds no ANS answer line" % name)
    check("withheld" in texts["session.log"], "session.log records the answer as withheld")


def block(src, start):
    """The brace-balanced block that opens at the first '{' after src[start]."""
    i = src.index("{", start); depth = 0
    for j in range(i, len(src)):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            return src[i:j + 1]
    raise ValueError("unbalanced braces")


def hook():
    src = open(os.path.join(TOP, "dosbox", "moohook.h")).read()
    code = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    k = code.find('if (c == "SECRET") {')
    check(k >= 0, "the hook has a SECRET handler")
    if k < 0:
        return
    body = block(code, k)
    logs = re.findall(r"mh_log\((.*?)\);", body, flags=re.S)
    check(len(logs) > 0, "the SECRET handler's log calls were found")
    for l in logs:
        args = [a.strip() for a in l.split(",")[1:]]
        check(not args, "SECRET handler log call passes no values: mh_log(%s)" % l.strip()[:60])
    st = block(code, code.index("static void mh_settail("))
    sec = block(st, st.index("if (mh.secret)"))
    check("withheld" in sec and "return;" in sec and "%d" not in sec,
          "mh_settail logs only 'withheld' while the copy check is up, then returns")
    tail = block(code, code.index("static void mh_at_tail("))
    m = re.search(r"if \(mh\.secret\) mh_log\(\"([^\"]*)\"", tail)
    check(bool(m) and "withheld" in m.group(1) and "%d" not in m.group(1),
          "mh_at_tail logs the game's own return as 'withheld' while the copy check is up")
    rej = [l for l in re.findall(r"mh_log\(\"(REJECT[^\"]*)\"([^;]*)\);", code) if "copy check" in l[0]]
    check(all(r[1].strip() == "" for r in rej), "refusals during the copy check echo nothing")


if __name__ == "__main__":
    front_end()
    hook()
    if FAILS:
        print("\nFAILED: %d check(s). A copy-check answer could reach a log or a command file." % len(FAILS))
        sys.exit(1)
    print("\nall checks passed")
