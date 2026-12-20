#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Scan a folder for anything that looks like a copy-check answer, or for files that must not ship.

  python3 tests/scan_for_answer_like.py [FOLDER ...]      (default: the whole set)

It flags:
  - lines that pass an answer: "ANS <number>" (the form every field answer is sent in, so a
    command transcript or log never belongs in the set), "SECRET <something>" sent as a command,
    an ANSWER or RET log line that names a value instead of "withheld" (a format string in
    source code, which holds % placeholders, is not a log line);
  - lines that talk about the copy check and also hold a small number that is not an address,
    so a person can look at them (these are shown as "look" and do not fail the scan);
  - files that must not ship: an answers or secret file, saves (*.GAM, CONFIG.MOO), memory
    dumps, logs, screenshots, pictures, archives, program files and any other binary file,
    and a .git folder.
Exit status 0 means nothing was flagged as a failure; 1 means something was.
"""
import os, re, sys

TOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAIL_LINE = [
    (re.compile(r"\bANS\s+\d"), "an ANS command with a number"),
    (re.compile(r"^\s*SECRET[ \t]+(?!=)\S"), "a SECRET command with a value"),
    (re.compile(r"\bANSWER\b[^\n%]*\bcmd=(?!\[withheld)[^%\n]*$"), "an ANSWER log line with a value"),
    (re.compile(r"\bRET\b[^\n%]*\bvia=hook\b[^%\n]*$"), "a RET log line with a value"),
]
WITHHELD = re.compile(r"withheld", re.I)
COPYTALK = re.compile(r"copy[- ]?(check|protection|question)", re.I)
SMALLNUM = re.compile(r"(?<![0-9A-Za-z_.x])([0-9]{1,3})(?![0-9A-Za-z_.])")
BAD_NAME = re.compile(r"(^|/)(answers?[^/]*|secret|\.git|[^/]*\.(gam|moo|dump|log|png|gif|jpe?g|bmp|pcx|"
                      r"zip|gz|tgz|tar|exe|com|ovl|lbx|dat|bin|o|obj|so|a|pyc)|__pycache__|shots)$", re.I)


def is_text(b):
    if b"\0" in b:
        return False
    try:
        b.decode("utf-8"); return True
    except UnicodeDecodeError:
        return False


def scan(root):
    fails, looks, files = [], [], 0
    for d, ds, fs in os.walk(root):
        for name in ds + fs:
            rel = os.path.relpath(os.path.join(d, name), root)
            if BAD_NAME.search(rel):
                fails.append((rel, 0, "a file or folder that must not ship"))
        for name in fs:
            p = os.path.join(d, name); rel = os.path.relpath(p, root); files += 1
            b = open(p, "rb").read()
            if not is_text(b):
                fails.append((rel, 0, "a binary file")); continue
            for n, line in enumerate(b.decode("utf-8").splitlines(), 1):
                for rx, what in FAIL_LINE:
                    if rx.search(line) and not WITHHELD.search(line):
                        fails.append((rel, n, what))
                if COPYTALK.search(line) and SMALLNUM.search(line) and not WITHHELD.search(line):
                    looks.append((rel, n, line.strip()[:110]))
    return files, fails, looks


def main(argv):
    roots = argv[1:] or [TOP]
    bad = 0
    for root in roots:
        files, fails, looks = scan(root)
        print("scanned %d files under %s" % (files, root))
        for rel, n, what in fails:
            print("FAIL  %s:%s  %s" % (rel, n, what))
        for rel, n, line in looks:
            print("look  %s:%s  %s" % (rel, n, line))
        print("  %d failure(s), %d line(s) to look at" % (len(fails), len(looks)))
        bad += len(fails)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
