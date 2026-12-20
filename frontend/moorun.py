#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""moorun.py - make a disposable run folder and start the hooked DOSBox in it.

  moorun.py RUN_DIR [SAVE.GAM]

Copies every file of the game folder (MOO_GAME) into RUN_DIR/c, never touching the originals.
RUN_DIR is deleted first if it already exists, with everything in it, so do not keep anything there.
It refuses to start if RUN_DIR is the game folder, lies inside it, or holds it.
With SAVE.GAM, that file goes in as SAVE7.GAM (the game's automatic-save slot, which the
start-up menu offers as "continue"), and SAVE.CONFIG.MOO, if present, as CONFIG.MOO.
Without it the game starts as installed, so the start-up menu offers a new game.
It refuses to start unless ORION.EXE and STARMAP.EXE are the version the hook was made for.
DOSBox runs with no window and no sound. The binary is MOO_DOSBOX (default: dosbox-moohook
on PATH); the configuration is dosbox.conf from MOO_CONF (default: ../dosbox/dosbox.conf).
"""
import hashlib, os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
GAME = os.environ.get("MOO_GAME", os.path.abspath("game"))
DOSBOX = os.environ.get("MOO_DOSBOX", "dosbox-moohook")
CONF = os.environ.get("MOO_CONF", os.path.join(HERE, "..", "dosbox", "dosbox.conf"))
SECRET = os.environ.get("MOOHOOK_SECRET", os.path.expanduser("~/.moohook/secret"))
# The hook recognises the two programs by file name only and acts at fixed addresses, so it must
# only ever run on the version these addresses were found in.
EXPECT = {"ORION.EXE": "b3d04fca9a7714bd92178b98c0119bc0", "STARMAP.EXE": "fb27ca6143eb9eee185b6a89b24b3b7a"}


def check_game():
    """Refuse, before anything is created or changed, unless both program files match."""
    for name, md5 in EXPECT.items():
        p = os.path.join(GAME, name)
        if not os.path.isfile(p):
            sys.exit("refused: %s not found in %s (set MOO_GAME to your game folder); "
                     "nothing was created or changed" % (name, GAME))
        got = hashlib.md5(open(p, "rb").read()).hexdigest()
        if got != md5:
            sys.exit("refused: %s has MD5 %s, but this interface supports only MD5 %s; "
                     "nothing was created or changed" % (name, got, md5))


def check_run_dir(rd):
    """Refuse, before anything is created or changed, if the run folder and the game folder overlap,
    because the run folder is deleted and rebuilt on every start."""
    r, g = os.path.realpath(rd), os.path.realpath(GAME)
    inside = lambda a, b: a == b or a.startswith(b.rstrip(os.sep) + os.sep)
    if inside(r, g) or inside(g, r):
        sys.exit("refused: the run folder %s is, or overlaps, the game folder %s; the run folder is deleted "
                 "on every start, so it must be separate; nothing was created or changed" % (rd, GAME))


def check_dosbox():
    """Refuse, before anything is created or changed, if the hooked DOSBox program cannot be found."""
    if not shutil.which(DOSBOX):
        sys.exit("refused: the hooked DOSBox program %s was not found; build it as BUILD-AND-RUN.md section 2 "
                 "says, then set MOO_DOSBOX to its full path or put it on your PATH as dosbox-moohook; nothing "
                 "was created or changed" % DOSBOX)


def start(rd, save=None, cycles="fixed 40000"):
    check_game()
    check_run_dir(rd)
    check_dosbox()
    rd = os.path.abspath(rd)
    if os.path.exists(rd):
        subprocess.run(["pkill", "-f", "%s -conf %s/" % (DOSBOX, rd)])
        shutil.rmtree(rd)
    os.makedirs(os.path.join(rd, "c")); os.makedirs(os.path.join(rd, "shots"))
    for f in os.listdir(GAME):
        p = os.path.join(GAME, f)
        if os.path.isfile(p):
            shutil.copy(p, os.path.join(rd, "c", f))
    if save:
        shutil.copy(save, os.path.join(rd, "c", "SAVE7.GAM"))
        cfg = save[:-4] + ".CONFIG.MOO"
        if os.path.exists(cfg):
            shutil.copy(cfg, os.path.join(rd, "c", "CONFIG.MOO"))
    for f in os.listdir(os.path.join(rd, "c")):
        os.chmod(os.path.join(rd, "c", f), 0o644)
    conf = open(CONF).read()
    conf = re.sub(r"(?m)^cycles=.*$", "cycles=" + cycles, conf)
    conf = conf.replace("mount c ./c", "mount c " + os.path.join(rd, "c"))
    conf = conf.replace("captures=./shots", "captures=" + os.path.join(rd, "shots"))
    open(os.path.join(rd, "dosbox.conf"), "w").write(conf)
    open(os.path.join(rd, "cmd.txt"), "w").close()
    os.makedirs(os.path.dirname(SECRET), mode=0o700, exist_ok=True)
    env = dict(os.environ, MOOHOOK_SECRET=SECRET, MOOHOOK_LOG=os.path.join(rd, "hook.log"),
               MOOHOOK_CMD=os.path.join(rd, "cmd.txt"), MOOHOOK_EXE=GAME,
               MOOHOOK_DUMP=os.path.join(rd, "mem.dump"),
               SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy")
    subprocess.Popen([DOSBOX, "-conf", os.path.join(rd, "dosbox.conf"), "-noconsole"], cwd=rd, env=env,
                     stdout=open(os.path.join(rd, "dosbox.out"), "w"), stderr=subprocess.STDOUT,
                     start_new_session=True)


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    start(sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else None)
