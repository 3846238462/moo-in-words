#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""moo1text.py - text front end for Master of Orion (1993), for use with your own copy of the game.

It talks to the hook in a DOSBox 0.74-3 build patched with dosbox/moohook.h:
  - writes answers to the hook's command file,
  - asks the hook for a raw memory export (a temporary file for this program only, never a log),
  - applies an allowlist to that export to print a fair snapshot,
  - prints numbered actions with labels we wrote ourselves.

Stars are shown by number and position, ship designs by slot number. The words of help pages, event news, colony notices and the race descriptions
are read from the running game and printed live, each line starting with "  |"; they
are never written to the session log, and MOO_NO_GAMETEXT=1 leaves them out.
The session log holds our labels and the hook commands only.

Usage:
  moo1text.py show            ask for a fresh export and print the screen
  moo1text.py render          print the last export again (no new request)
  moo1text.py do N [a [b]]    take action N (a = slider value, or a b = grid cell)
Environment: MOO_RUN (run directory with cmd.txt, hook.log, mem.dump), MOO_GAME (game dir),
MOOHOOK_SECRET (copy-check side file; must match the hook's, and lie outside every run folder).
"""
import json, os, struct, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = os.environ.get("MOO_RUN", os.path.abspath("run"))
GAME = os.environ.get("MOO_GAME", os.path.abspath("game"))
CMD = os.path.join(RUN, "cmd.txt")
LOG = os.path.join(RUN, "hook.log")
DUMP = os.path.join(RUN, "mem.dump")
STATE = os.path.join(RUN, "fe-state.json")
SLOG = os.path.join(RUN, "session.log")
CONFIRMF = os.path.join(RUN, "fe-confirm.json")   # pending replace-a-save question
SECRETF = os.path.expanduser("~/.moohook/secret")   # the player's own; outside every run folder and package

sys.path.insert(0, HERE)
import re  # noqa: E402
import parse_mz  # noqa: E402  (MZ/overlay layout parser, in this folder)

# ---------------------------------------------------------------- memory export
class Mem:
    def __init__(self, path):
        d = open(path, "rb").read()
        if d[:4] != b"MHD2":
            raise SystemExit("not a v2 export")
        (self.seq, self.prog, self.state, self.loadseg, self.ds, self.ss, self.sp, self.bp,
         self.rip, self.rcs, cs_off) = struct.unpack_from("<IHHHHHHHHHi", d, 4)
        self.cs_off = cs_off
        self.m = d[len(d) - 0xA0000:]

    def w(self, lin):
        return struct.unpack_from("<H", self.m, lin)[0]

    def s(self, lin):
        return struct.unpack_from("<h", self.m, lin)[0]

    def b(self, lin):
        return self.m[lin]

    def dg(self, off):            # signed word in DGROUP
        return self.s(self.ds * 16 + off)

    def dgu(self, off):
        return self.w(self.ds * 16 + off)

    def farptr(self, off):        # far pointer stored in DGROUP -> linear address
        o = self.dgu(off); sg = self.dgu(off + 2)
        return sg * 16 + o

# ---------------------------------------------------------------- screen identity
# The calling routines that tell screens apart, by program (0 = STARMAP.EXE, 1 = ORION.EXE), segment
# (resident segment number, or "ovN" for overlay N), start and end offset, and our own systematic name
# (sm/s = resident segment, smov/ov = overlay, then the segment number and start offset). Only these
# spans get a name; any other caller is shown by segment and offset alone. End None = to the segment's end.
SCREEN_ROUTINES = [
    (0, "3", 0x1636, 0x175f, "sm3_f1636"),
    (0, "4", 0x042d, 0x057c, "sm4_f042d"),
    (0, "5", 0x0332, 0x0412, "sm5_f0332"),
    (0, "5", 0x0687, 0x074e, "sm5_f0687"),
    (0, "8", 0x1030, 0x13a6, "sm8_f1030"),
    (0, "10", 0x04ee, 0x08b4, "sm10_f04ee"),
    (0, "10", 0x09f7, 0x0c74, "sm10_f09f7"),
    (0, "10", 0x16ee, 0x1a01, "sm10_f16ee"),
    (0, "ov1", 0x0000, 0x02e4, "smov1_f0000"),
    (0, "ov1", 0x0319, 0x0596, "smov1_f0319"),
    (0, "ov1", 0x0675, 0x0930, "smov1_f0675"),
    (0, "ov2", 0x0000, 0x0788, "smov2_f0000"),
    (0, "ov3", 0x12ae, 0x172b, "smov3_f12ae"),
    (0, "ov3", 0x172b, 0x1cf6, "smov3_f172b"),
    (0, "ov3", 0x1cf6, 0x22c1, "smov3_f1cf6"),
    (0, "ov3", 0x22c1, 0x2888, "smov3_f22c1"),
    (0, "ov3", 0x2888, 0x2f6d, "smov3_f2888"),
    (0, "ov3", 0x2f6d, 0x359c, "smov3_f2f6d"),
    (0, "ov3", 0x359c, 0x3f38, "smov3_f359c"),
    (0, "ov3", 0x3f38, 0x467a, "smov3_f3f38"),
    (0, "ov5", 0x0473, 0x0cfe, "smov5_f0473"),
    (0, "ov8", 0x0000, 0x029e, "smov8_f0000"),
    (0, "ov8", 0x0fe4, 0x11b9, "smov8_f0fe4"),
    (0, "ov9", 0x0000, 0x0477, "smov9_f0000"),
    (0, "ov9", 0x138c, 0x1e32, "smov9_f138c"),
    (0, "ov10", 0x0000, 0x04c1, "smov10_f0000"),
    (0, "ov10", 0x45eb, 0x47a5, "smov10_f45eb"),
    (0, "ov11", 0x0000, 0x0f6d, "smov11_f0000"),
    (0, "ov11", 0x2649, 0x2e37, "smov11_f2649"),
    (0, "ov11", 0x354b, None, "smov11_f354b"),
    (0, "ov12", 0x0000, 0x05e2, "smov12_f0000"),
    (0, "ov12", 0x0cd6, 0x117f, "smov12_f0cd6"),
    (0, "ov12", 0x179e, 0x1927, "smov12_f179e"),
    (0, "ov12", 0x1d1b, 0x1e33, "smov12_f1d1b"),
    (0, "ov12", 0x22ac, 0x2842, "smov12_f22ac"),
    (0, "ov12", 0x2b15, 0x2bb6, "smov12_f2b15"),
    (0, "ov12", 0x2c17, 0x2f34, "smov12_f2c17"),
    (0, "3", 0x05f6, 0x0679, "sm3_f05f6"),
    (0, "ov13", 0x0000, 0x0648, "smov13_f0000"),
    (0, "ov13", 0x0a3e, 0x0c82, "smov13_f0a3e"),
    (0, "ov13", 0x17e3, 0x185e, "smov13_f17e3"),
    (0, "ov13", 0x1436, 0x160b, "smov13_f1436"),
    (0, "ov14", 0x0000, 0x18d9, "smov14_f0000"),
    (0, "ov15", 0x0000, 0x04f1, "smov15_f0000"),
    (0, "ov15", 0x07b6, 0x0e42, "smov15_f07b6"),
    (0, "ov17", 0x0000, 0x0889, "smov17_f0000"),
    (0, "ov17", 0x1597, 0x1684, "smov17_f1597"),
    (0, "ov17", 0x1d63, 0x1e1d, "smov17_f1d63"),
    (0, "ov17", 0x278b, 0x2a06, "smov17_f278b"),
    (0, "ov17", 0x2b23, 0x2be5, "smov17_f2b23"),
    (0, "ov18", 0x0000, 0x13ab, "smov18_f0000"),
    (0, "ov19", 0x05a1, 0x0743, "smov19_f05a1"),
    (0, "ov19", 0x0a59, 0x0cf4, "smov19_f0a59"),
    (0, "ov21", 0x02c6, 0x05f8, "smov21_f02c6"),
    (1, "ov0", 0x0000, 0x08dd, "ov0_f0000"),
    (1, "ov1", 0x067d, 0x07eb, "ov1_f067d"),
    (1, "ov1", 0x08c5, 0x0a23, "ov1_f08c5"),
    (1, "ov2", 0x0000, 0x02b2, "ov2_f0000"),
    (1, "ov3", 0x0000, 0x046f, "ov3_f0000"),
]

_EXE = {}
def exeinfo(prog=0):
    """prog 0 = STARMAP.EXE (names smN_/smovN_), 1 = ORION.EXE (names sN_/ovN_)."""
    if prog not in _EXE:
        exe = "STARMAP.EXE" if prog == 0 else "ORION.EXE"
        p = os.path.join(GAME, exe)
        E = {}
        E["data"] = open(p, "rb").read()
        E["mz"] = parse_mz.parse(p, E["data"])
        E["pre"] = ("sm", "smov") if prog == 0 else ("s", "ov")
        E["data_start"] = 0x3176 if prog == 0 else 0x1ec0
        _EXE[prog] = E
    return _EXE[prog]

def funcname(seg, off, prog=0):
    for p, s, lo, hi, n in SCREEN_ROUTINES:
        if p == prog and s == seg and lo <= off and (hi is None or off < hi):
            return n
    return None

def identify(mem, rcs, rip):
    """Return (segment-name, offset, function) for a far return address in STARMAP or ORION."""
    prog = 1 if mem.prog == 1 else 0
    E = exeinfo(prog); mz = E["mz"]; data = E["data"]; pre = E["pre"]
    rel = (rcs - mem.loadseg) & 0xffff
    if rel < E["data_start"]:
        best = None
        for i, s in enumerate(mz["seg_table"]):
            if s["kind"] == 1 and s["para"] <= rel and (best is None or s["para"] >= mz["seg_table"][best]["para"]):
                best = i
        seg = mz["seg_table"][best]["para"]
        off = (rel - seg) * 16 + rip
        return ("%s%d" % (pre[0], best), off, funcname(str(best), off, prog))
    lin = rcs * 16 + rip
    W = 24
    have = mem.m[lin - W:lin]
    scores = []
    for n, ov in enumerate(mz["overlays"]):
        fo = ov["payload_at"]
        if rip < W or rip > ov["size"]:
            continue
        ref = data[fo + rip - W: fo + rip]
        miss = sum(1 for a, b in zip(have, ref) if a != b)
        scores.append((miss, n))
    scores.sort()
    if scores and scores[0][0] <= 6 and (len(scores) == 1 or scores[1][0] > scores[0][0]):
        n = scores[0][1]
        return ("ov%d" % n, rip, funcname("ov%d" % n, rip, prog))
    return ("?", rip, None)

def frames(mem, depth=6):
    """Walk the BP chain from the wait: list of (bp, identity) for each caller."""
    out = []
    bp = mem.bp
    ssb = mem.ss * 16
    for _ in range(depth):
        if bp == 0 or ssb + bp + 6 > len(mem.m):
            break
        rip = mem.w(ssb + bp + 2); rcs = mem.w(ssb + bp + 4)
        ident = identify(mem, rcs, rip)
        nbp = mem.w(ssb + bp)
        out.append((nbp, ident))
        bp = nbp
    return out

# ---------------------------------------------------------------- field table
STARMAP = dict(cnt=0xec68, tbl=0xec6e)
ORION = dict(cnt=0x9b60, tbl=0x9b66)
KINDS = {0: "button", 1: "toggle", 2: "set-on", 3: "radio", 4: "text", 5: "hotspot", 6: "slider",
         7: "hot area", 8: "hidden word", 9: "value button", 10: "list item", 11: "grid"}

def fields(mem):
    P = ORION if mem.prog == 1 else STARMAP
    n = mem.dgu(P["cnt"])
    t = mem.farptr(P["tbl"])
    out = {}
    for i in range(1, min(n, 400)):
        e = t + i * 0x26
        x0, y0, x1, y1, kind = (mem.s(e), mem.s(e + 2), mem.s(e + 4), mem.s(e + 6), mem.w(e + 8))
        out[i] = dict(i=i, x0=x0, y0=y0, x1=x1, y1=y1, kind=kind, en=mem.w(e + 0x12),
                      lo=mem.s(e + 0x16), hi=mem.s(e + 0x18), cw=mem.s(e + 0x18), ch=mem.s(e + 0x1a),
                      boxed=not (x0 == 500 and y0 == 500), key=mem.b(e + 0x24) if hasattr(mem, "b") else mem.w(e + 0x24) & 0xff)
    return out

# ---------------------------------------------------------------- fair snapshot (allowlist)
PL, PL_SZ = 0xcb72, 0xb8
FL, FL_SZ = 0xcb6a, 0x1c
TR, TR_SZ = 0xcb6e, 0x12
EMP = 0x786e

def game(mem):
    g = dict(turn=mem.dg(0xcc84), nstars=mem.dg(0xcb86), nemp=mem.dg(0xcb8a), sel=mem.dg(0xcc80),
             nfleets=mem.dg(0xcc86), ntrans=mem.dg(0xcc88))
    pl = mem.farptr(PL)
    seen_owner = mem.farptr(0x772e); seen_pop = mem.farptr(0x772a)
    seen_bases = mem.farptr(0x7722); seen_fact = mem.farptr(0x7726)
    stars = []
    for i in range(max(0, min(g["nstars"], 108))):
        r = pl + i * PL_SZ
        st = dict(n=i, x=mem.s(r + 0xc), y=mem.s(r + 0xe), explored=mem.s(r + 0x7c) != 0,
                  inrange=mem.s(r + 0x94))
        if st["explored"]:
            # what the explored-planet panel shows: class, one feature line,
            # unrest, maximum population; nothing for unexplored stars
            env = mem.s(r + 0x20)
            st["env"] = env
            if env != 0:
                mineral = mem.s(r + 0x28)
                st["feature"] = ("growth", mem.s(r + 0x26)) if mineral == 2 else ("mineral", mineral)
                st["unrest"] = mem.s(r + 0xb4)
                st["maxpop"] = max(10, mem.s(r + 0x1e) - mem.s(r + 0x34))
                if mem.s(r + 0x36) == 0:
                    # runtime-checked against a screenshot: your own colony's panel
                    # shows the +0x1e figure as its maximum (it read 100 while +0x34 was 87, so the
                    # explored-planet formula above showed 13 and was wrong for own colonies)
                    st["maxpop"] = mem.s(r + 0x1e)
        owner = mem.s(r + 0x36)
        if owner == 0:
            st.update(own=True, pop=mem.s(r + 0x3a), fact=mem.s(r + 0x3e),
                      sliders=[mem.s(r + 0x50 + 2 * k) for k in range(5)],
                      locks=[mem.s(r + 0x72 + 2 * k) for k in range(5)],
                      build=mem.s(r + 0x5a), reloc=mem.s(r + 0x5c), tr_n=mem.s(r + 0x6c), tr_to=mem.s(r + 0x6e))
        else:
            # from the game's code; runtime-checked on one unexplored star:
            # the map shows a star's owner by its name colour: the live owner while the star is
            # scanned now (+0x88), otherwise the last-seen owner. The side panel of an unexplored
            # star says only "unexplored" (no numbers). An explored rival star's panel shows
            # population and bases: live while scanned, otherwise the last-seen numbers. Factories
            # are not on that panel; the last-seen factory count appears on the exploration report.
            scanned = mem.s(r + 0x88) != 0
            so = owner if scanned else mem.s(seen_owner + 2 * i)
            st["own"] = False
            if so > 0:
                st.update(seen_owner=so, scanned=scanned)
                if st["explored"]:
                    if scanned:
                        st.update(seen_pop=mem.s(r + 0x3a), seen_bases=mem.s(r + 0x5e))
                    else:
                        st.update(seen_pop=mem.s(seen_pop + 2 * i), seen_bases=mem.s(seen_bases + 2 * i))
        stars.append(st)
    fl = mem.farptr(FL)
    fleets = []
    for i in range(max(0, min(g["nfleets"], 260))):
        r = fl + i * FL_SZ
        owner = mem.s(r)
        counts = [mem.s(r + 0xa + 2 * k) for k in range(6)]
        if owner == 0:
            fleets.append(dict(n=i, own=True, x=mem.s(r + 2), y=mem.s(r + 4), dest=mem.s(r + 6),
                               speed=mem.s(r + 8), counts=counts))
        elif mem.b(r + 0x16) != 0:       # visible to the player
            fleets.append(dict(n=i, own=False, owner=owner, x=mem.s(r + 2), y=mem.s(r + 4),
                               ships=sum(c for c in counts if c > 0)))
    tr = mem.farptr(TR)
    trans = []
    for i in range(max(0, min(g["ntrans"], 100))):
        r = tr + i * TR_SZ
        if mem.s(r) == 0:
            trans.append(dict(n=i, x=mem.s(r + 2), y=mem.s(r + 4), dest=mem.s(r + 6)))
        elif mem.b(r + 0xa) != 0:
            # the map draws a rival transport when its visible byte +0xa is set
            # (smov16_f02c9, from the game's code); its destination is not drawn
            trans.append(dict(n=i, x=mem.s(r + 2), y=mem.s(r + 4), owner=mem.s(r)))
    # player's orbit table: ships in orbit by star and design slot (empire 0)
    orbit = {}
    for i in range(len(stars)):
        row = [mem.w(mem.ds * 16 + 0x7c1c + (i * 12 + k) * 2) for k in range(6)]
        if any(row):
            orbit[i] = row
    # the map draws each empire's ships in orbit at every star whose +0x88 scan flag is
    # set, from that empire's orbit table (DG 0x7c1c + 0xdd4*e, designs 0x7c0e + 0xdd4*e;
    # smov16_f02c9, from the game's code). Only which empires are there is drawn, not how many ships.
    rorbit = {}
    for i in range(len(stars)):
        if mem.s(mem.farptr(PL) + i * PL_SZ + 0x88) == 0:
            continue
        for e in range(1, max(1, min(g["nemp"], 6))):
            nd = max(0, min(mem.dg(0x7c0e + 0xdd4 * e), 6))
            if any(mem.w(mem.ds * 16 + 0x7c1c + 0xdd4 * e + (i * 12 + k) * 2) for k in range(nd)):
                rorbit.setdefault(i, []).append(e)
    ev = mem.farptr(0x778c)
    events = {}
    for flag, star, lab in ((0x2c, 0x30, "disease outbreak"), (0x3a, 0x3e, "unstable star"),
                            (0x56, 0x5a, "comet threat"), (0x62, 0x66, "raiders"), (0x44, 0x48, "industrial accident")):
        if mem.s(ev + flag) != 0:
            events.setdefault(mem.s(ev + star), lab)
    for st in stars:
        if st["explored"] and st.get("env") and st["n"] in events:
            st["event"] = events[st["n"]]
    research = dict(alloc=[mem.dg(0x7bac + 2 * k) for k in range(6)],
                    locks=[mem.dg(0x7c00 + 2 * k) for k in range(6)])
    g.update(stars=stars, fleets=fleets, trans=trans, orbit=orbit, rorbit=rorbit, research=research,
             reserve=struct.unpack_from("<i", mem.m, mem.ds * 16 + 0x7b6a)[0])
    return g

# ---------------------------------------------------------------- labels per screen
def A(label, cmd, need=None):
    return dict(label=label, cmd=cmd, need=need)

COLONY = ["ship spending", "defence spending", "industry spending", "ecology spending", "research spending"]

def at(F, kind, x0, y0):
    for f in F.values():
        if f["kind"] == kind and f["x0"] == x0 and f["y0"] == y0:
            return f["i"]
    return None

def by_kind(F, kinds):
    return [f for f in F.values() if f["kind"] in kinds]

def valid(F, idx):
    return idx is not None and idx in F

def screen_starmap(mem, F, g):
    acts = []
    # pending colony notices (count at game record +0x2f6) put a hotspot over the map; the turn
    # cannot end until it is answered (smov14_f0000; runtime-checked: end-turn answers were ignored meanwhile)
    if mem.s(mem.farptr(0x778c) + 0x2f6) != 0:
        for f in F.values():
            if f["x0"] == 6 and f["y0"] == 6 and f["kind"] in (5, 7):
                acts.append(A("dismiss the colony notice that is up (its words are shown above)", "ANS %d" % f["i"]))
    for code, var, lab in ((1, 0x74c4, "open the game menu (save, load, quit)"), (6, 0x74ba, "open the planets list"), (7, 0x74b8, "open the research screen"),
                           (8, 0x74b6, "end the turn")):
        i = mem.dg(var)
        if valid(F, i):
            acts.append(A(lab, "ANS %d" % i))
    for s in range(g["nstars"]):
        i = mem.dg(0x73de + 2 * s)
        if valid(F, i):
            acts.append(A("select star %d" % s, "ANS %d" % i))
    for s in range(g["nstars"]):
        i = mem.dg(0xd560 + 2 * s)
        if valid(F, i):
            acts.append(A("send ships from orbit at star %d" % s, "ANS %d" % i))
    own = {f["n"] for f in g["fleets"] if f["own"]}
    for k in range(max(0, g["nfleets"])):
        i = mem.dg(0xdb38 + 2 * k)
        if valid(F, i) and k in own:
            acts.append(A("redirect fleet %d" % k, "ANS %d" % i))
    for j, var in enumerate((0xdd5a, 0xdd54, 0xdd58, 0xdd56, 0xdd52)):
        i = mem.dg(var)
        if valid(F, i) and F[i]["kind"] == 6:
            acts.append(A("set %s of the selected colony (0..100)" % COLONY[j], "SLIDER %d {a}" % i, "value"))
    for j in range(5):
        for var, lab in ((0xdd46, "lock or unlock %s"), (0x7536, "lower %s a step"), (0x752a, "raise %s a step")):
            i = mem.dg(var + 2 * j)
            if valid(F, i):
                acts.append(A(lab % COLONY[j], "ANS %d" % i))
    i = mem.dg(0xdd60)
    if valid(F, i):
        acts.append(A("change which ship design the colony builds", "ANS %d" % i))
    # ---- more star-map buttons (codes from smov14_f0000) ----
    i = mem.dg(0x74c2)   # bottom-bar button for code 2 (ship design, smov2_f0000)
    if valid(F, i):
        acts.append(A("open the ship design screen", "ANS %d" % i))
    for code, var, lab in ((3, 0x74c0, "open the fleet list"), (4, 0x74be, "open the galaxy overview map"),
                           (5, 0x74bc, "open the races screen (diplomacy, espionage, reports)")):
        i = mem.dg(var)
        if valid(F, i):
            acts.append(A(lab, "ANS %d" % i))
    i = mem.dg(0xdd5e)
    if valid(F, i):
        acts.append(A("relocate: choose the star where new ships from the selected colony gather", "ANS %d" % i))
    i = mem.dg(0xdd5c)
    if valid(F, i):
        acts.append(A("send troop transports from the selected colony", "ANS %d" % i))
    i = at(F, 7, 0xe3, 0x18)
    if i is not None:
        acts.append(A("open the planet close-up of the selected colony (picture panel)", "ANS %d" % i))
    sel = g["sel"]
    if 0 <= sel < len(g["stars"]) and g["stars"][sel]["explored"]:
        vx, vy = mem.dg(0x7714), mem.dg(0x7712)
        st = g["stars"][sel]
        i = at(F, 7, (st["x"] - vx) * 2 + 6, (st["y"] - vy) * 2 + 6)
        if i is not None and i not in [mem.dg(0x73de + 2 * k) for k in range(g["nstars"])]:
            acts.append(A("open the planet close-up of selected star %d (click the star again)" % sel, "ANS %d" % i))
    for k in range(max(0, min(g["ntrans"], 100))):
        i = mem.dg(0xda70 + 2 * k)
        if valid(F, i):
            own_t = mem.s(mem.farptr(TR) + k * TR_SZ) == 0
            acts.append(A("look at transport %d (%s)" % (k, "yours" if own_t else "empire %d" % mem.s(mem.farptr(TR) + k * TR_SZ)), "ANS %d" % i))
    for k in range(max(0, g["nfleets"])):
        i = mem.dg(0xdb38 + 2 * k)
        if valid(F, i) and k not in own:
            acts.append(A("look at the fleet in flight of empire %d (fleet %d)" % (mem.s(mem.farptr(FL) + k * FL_SZ), k), "ANS %d" % i))
    for j in range(1, max(1, min(g["nemp"], 6))):
        for s2 in range(g["nstars"]):
            i = mem.dg(0xd560 + 216 * j + 2 * s2)
            if valid(F, i):
                acts.append(A("look at empire %d's ships in orbit at star %d" % (j, s2), "ANS %d" % i))
    for var, lab in ((0x4ee2, "open the spies-caught page (keyboard shortcut; read-only)"),
                     (0x4f98, "open the missile-bases question for the selected colony (keyboard shortcut; asks before acting)")):
        want = chr(mem.b(mem.ds * 16 + var)).upper()
        hits = [f for f in F.values() if not f["boxed"] and f["kind"] == 7 and chr(f["key"]).upper() == want and f["key"]]
        if len(hits) == 1:
            acts.append(dict(A(lab, "ANS %d" % hits[0]["i"]), kb=True))
    for f in by_kind(F, (11,)):
        acts.append(A("move the map view: point x y in the view (x 0..107, y 0..85; 54 43 is the centre)", "GRID %d {a} {b}" % f["i"], "cell"))
    return acts

def screen_planets(mem, F, g):
    acts = []
    lst = mem.dgu(0xd20a); top = mem.dg(0xd20c); n = mem.dg(0xd210)
    for r in range(12):
        i = at(F, 7, 7, r * 11 + 0x15)
        if i is not None and r + top < n:
            star = mem.s(mem.ds * 16 + lst + 2 * (r + top))
            acts.append(A("pick own colony at star %d (back to the map)" % star, "ANS %d" % i))
    for kind, x, y, lab in ((0, 0x124, 0x9f, "scroll the list up"), (0, 0x124, 0xb0, "scroll the list down"),
                            (0, 0x100, 0xb5, "close the list")):
        i = at(F, kind, x, y)
        if i is not None:
            acts.append(A(lab, "ANS %d" % i))
    for f in by_kind(F, (6,)):
        if f["x0"] == 0xd5 and f["y0"] == 0xa0:
            acts.append(A("set the planets-list slider (game units %d..%d)" % (f["lo"], f["hi"]), "SLIDER %d {a}" % f["i"], "value"))
    for x, lab in ((0xd0, "lower the planets-list slider by 5"), (0xf7, "raise the planets-list slider by 5")):
        for k in (7,):
            i = at(F, k, x, 0x9d)
            if i is not None:
                acts.append(A(lab, "ANS %d" % i)); break
    return acts

def screen_research(mem, F, g):
    acts = []
    for a in range(6):
        y = a * 0x15 + 0x16
        for f in by_kind(F, (6,)):
            if f["x0"] == 0xe3 and f["y0"] == y:
                acts.append(A("set %s research spending (0..100)" % TECHFIELD[a], "SLIDER %d {a}" % f["i"], "value"))
        for x, lab in ((0xa8, "lock or unlock %s research spending"), (0xdf, "lower %s research spending a step"),
                       (0x117, "raise %s research spending a step")):
            for k in (7,):
                i = at(F, k, x, y)
                if i is not None:
                    acts.append(A(lab % TECHFIELD[a], "ANS %d" % i)); break
    for a, (x, y) in enumerate(((5, 4), (0x37, 4), (0x6d, 4), (5, 0x13), (0x37, 0x13), (0x6d, 0x13))):
        i = at(F, 7, x, y)
        if i is not None:
            acts.append(A("open the %s tab (lists known %s technologies)" % (TECHFIELD[a], TECHFIELD[a]), "ANS %d" % i))
    top = mem.dg(0xd206)
    for k in range(16):
        i = at(F, 7, 9, k * 7 + 0x25)
        if i is not None:
            acts.append(A("highlight list entry %d (shows its description)" % (top + k + 1), "ANS %d" % i))
    for (x, y, lab) in ((0x9d, 0x23, "scroll the list up"), (0x9d, 0x8d, "scroll the list down")):
        i = at_any(F, x, y)
        if i is not None:
            acts.append(A(lab, "ANS %d" % i))
    i = at(F, 0, 0x115, 0xb5)
    if i is not None:
        acts.append(A("close the research screen", "ANS %d" % i))
    return acts

def dgl(mem, off):
    """Signed long (two words) in DGROUP."""
    v = mem.dgu(off) | (mem.dgu(off + 2) << 16)
    return v - (1 << 32) if v & 0x80000000 else v

def research_chance(mem, i, pct):
    """smov9_f2d5f (pct False: breakthrough chance shown as N%) and smov9_f2f3e (pct True: progress shown
    as the bulb filling), from the game's code. Points DG 0x7bb8 (long per area), cost DG 0x7bdc (long),
    spending share DG 0x7bac, total research DG 0x7b62 (long). C division truncates toward zero."""
    def q_(a, b): return int(a / b) if b else 0
    t, pts, sh, tot = dgl(mem, 0x7bdc + 4 * i), dgl(mem, 0x7bb8 + 4 * i), mem.dg(0x7bac + 2 * i), dgl(mem, 0x7b62)
    if t == 0 or sh == 0:
        return 0
    q = q_(pts * 3, 20)
    cur = q_(sh * tot, 100)
    if cur * 2 < q:
        q = cur * 2
    sm = pts + q + cur
    if pct:
        r = q_(sm * 100, t)
    else:
        r = 0 if sm <= t else q_(q_((sm - t) * 50, t), 2)
    return max(0, min(99, r))

def tech_kind(mem, area1, n):
    """(type, value) of project N of research area AREA1 (1-based) from the tech table (far DG 0x7324,
    6 bytes per entry; smov9_f2cf0 / smov9_f2d1e)."""
    r = mem.farptr(0x7324) + 6 * ((area1 - 1) * 50 + n - 1)
    t = mem.b(r); t = t - 256 if t > 127 else t
    v = mem.b(r + 1); v = v - 256 if v > 127 else v
    return t, (v if t != -1 else 0)

def known_list(mem, area):
    """Known projects of an area, as the player's tech record lists them (far DG 0xcb66 + 0x2dc + 60*area,
    count DG 0x7bf4 + 2*area; smov9_f1e32)."""
    base = mem.farptr(0xcb66) + 0x2dc + 60 * area
    n = max(0, min(mem.dg(0x7bf4 + 2 * area), 60))
    out = []
    for k in range(n):
        v = mem.b(base + k)
        out.append(v - 256 if v > 127 else v)
    return out

def research_item_name(mem, area, n):
    """List-entry words as smov9_f2aa6 builds them (game text)."""
    d = mem.ds * 16
    def S(o): return gt_cstr(mem, d + o, 60)
    aname = gt_cstr(mem, d + mem.w(d + 0x160 + 2 * (area + 1)), 30)
    if n == 0:
        return gt_clean(aname + S(0x3dfe))
    if n == -2:
        return gt_clean(S(0x3e0a))
    if n == -1:
        return gt_clean(S(0x3e1a))
    if n > 50:
        return gt_clean(S(0x3e27) + aname + S(0x3e31) + gt_cstr(mem, d + mem.w(d + 0x1f6 + 2 * (n // 5)), 10))
    return gt_clean(tech_words(area, n)[0])

def research_effects(mem):
    """The six current-effect lines (smov9_f1fa2, from the game's code), rebuilt from fixed words and figures."""
    d = mem.ds * 16
    def S(o): return gt_cstr(mem, d + o, 60).decode("ascii", "replace")
    def last(area, kind, mult):
        v = 0
        for n in known_list(mem, area):
            if n > 0 and tech_kind(mem, area + 1, n)[0] == kind:
                v = tech_kind(mem, area + 1, n)[1] * mult
        return v
    con = last(1, 7, 5) + last(1, 15, 10)
    ff = last(2, 16, 10)
    wp = last(5, 21, 5)
    if wp > 10:
        wp += 5
    return [S(0x3d79) + str(mem.dg(0x7b8a)) + S(0x3d88) + str(mem.dg(0x7b94)) + S(0x3d9a),
            S(0x3d9f) + str(mem.dg(0x7b9a) * 10) + S(0x3dae) + str(con) + S(0x3d27),
            S(0x3db0) + str(ff) + S(0x3d27),
            S(0x3dc0) + str(mem.dg(0x7b7e)) + S(0x3dcc) + str(mem.dg(0x7b7c)) + S(0x3de1),
            S(0x3de5) + str(mem.dg(0x7b9c)) + S(0x3df1),
            S(0x3db0) + str(wp) + S(0x3d27)]

def research_text(mem):
    """Research screen (smov9_f138c, drawn by smov9_f1fa2; from the game's code, runtime-checked against a screenshot)."""
    L = ["Total research: %d BC a turn (as the panel shows)." % dgl(mem, 0x7b62)]
    L.append("Research areas (the screen lists them in this order; spending share, lock, tech level, progress):")
    under = []
    for i in range(6):
        lvl, sh, lk = mem.dg(0x7ba0 + 2 * i), mem.dg(0x7bac + 2 * i), mem.dg(0x7c00 + 2 * i)
        ch = research_chance(mem, i, False)
        if lvl >= 99:
            prog = "highest level reached (the screen shows MAX)"
        elif ch > 0:
            prog = "breakthrough chance %d%% shown" % ch
        else:
            # the bulb's lit part is v*4/50 of its 8 rows (smov9_f1fa2), so only that coarse step is passed on
            prog = "bulb lit %d of 8 rows (no breakthrough chance shown yet)" % (research_chance(mem, i, True) * 4 // 50)
        cur = mem.dg(0x7bd0 + 2 * i)
        L.append("  %d. %s: spending %d%%%s, level %d, %s; project under way: %s." % (
            i + 1, TECHFIELD[i], sh, " (locked)" if lk else "", lvl, prog, "none" if cur == 0 else "yes (named below)"))
        if cur:
            under.append("%s: %s" % (TECHFIELD[i], research_item_name(mem, i, cur)))
    L.append("  The screen gives each project's progress only as the bulb or the percentage; its cost shows when it is chosen.")
    area, n, top, hi = mem.dg(0xd204), mem.dg(0xd202), mem.dg(0xd206), mem.dg(0xd200)
    lst = mem.ds * 16 + mem.dgu(0xd208)
    items = [mem.s(lst + 2 * k) for k in range(max(0, min(n, 60)))]
    shown = list(range(top, min(top + 16, n)))
    L.append("Tab open: %s. The list shows %d of its %d entries (entries %d to %d); the last entry is the project "
             "under way when there is one; entry %d is highlighted and described in the box below the list." % (
             TECHFIELD[area] if 0 <= area < 6 else "?", len(shown), n, top + 1, top + len(shown), top + hi + 1))
    if GT_OFF:
        return L + ["(game text left out: MOO_NO_GAMETEXT=1)"]
    texts = ["Projects under way: " + ("; ".join(under) if under else "none")]
    texts += ["Effect lines: " + " | ".join(gt_clean(t.encode()) for t in research_effects(mem))]
    texts += ["%d. %s%s" % (k + 1, research_item_name(mem, area, items[k]), " (highlighted)" if k == top + hi else "")
              for k in range(len(items))]
    texts += ["Highlighted entry's description: " + gt_clean(gt_cstr(mem, mem.ds * 16 + 0xde24))]
    return L + [GT_HEAD] + gt_lines(texts)

def stars_dest(mem, F, g, verb):
    acts = []
    for s in range(g["nstars"]):
        i = mem.dg(0x73de + 2 * s)
        if valid(F, i):
            acts.append(A("%s star %d" % (verb, s), "ANS %d" % i))
    return acts

def screen_send(mem, F, g):
    acts = []
    designs = [mem.dg(0xd4de + 2 * k) for k in range(max(0, min(mem.dg(0xd4dc), 6)))]
    for row, d in enumerate(designs):
        y = row * 26 + 35
        for x, lab in ((0x109, "send none of design %d"), (0x115, "send fewer of design %d"),
                       (0x120, "send more of design %d"), (0x12b, "send all of design %d")):
            i = at(F, 0, x, y)
            if i is not None:
                acts.append(A(lab % (d + 1), "ANS %d" % i))
    acts += stars_dest(mem, F, g, "choose destination")
    for x, lab in ((271, "send the chosen ships"), (227, "cancel")):
        i = at(F, 0, x, 180)
        if i is not None:
            acts.append(A(lab, "ANS %d" % i))
    for f in by_kind(F, (11,)):
        acts.append(A("move the map view: point x y in the view (x 0..107, y 0..85; 54 43 is the centre)", "GRID %d {a} {b}" % f["i"], "cell"))
    return acts

def screen_redirect(mem, F, g):
    mode = mem.dg(0xd4b2)
    k = mem.dg(0x74d8)
    fl = mem.farptr(FL) + k * FL_SZ
    if mem.s(fl) != 0 or mode == 0:
        acts = stars_dest(mem, F, g, "leave this view and select")
    else:
        acts = stars_dest(mem, F, g, "choose new destination")
    for x, lab in ((0x10f, "confirm the new destination"), (0xe3, "cancel")):
        i = at(F, 0, x, 0xa3)
        if i is not None:
            acts.append(A(lab, "ANS %d" % i))
    for f in by_kind(F, (11,)):
        acts.append(A("move the map view: point x y in the view (x 0..107, y 0..85; 54 43 is the centre)", "GRID %d {a} {b}" % f["i"], "cell"))
    return acts

def screen_unknown(mem, F, g):
    acts = []
    for f in F.values():
        if f["kind"] in (0, 5, 7, 9) and f["boxed"]:
            acts.append(A("unlabelled %s at %d,%d" % (KINDS[f["kind"]], f["x0"], f["y0"]), "ANS %d" % f["i"]))
        if f["kind"] == 10 and f["en"] and f["boxed"]:
            acts.append(A("unlabelled list item at %d,%d" % (f["x0"], f["y0"]), "ANS %d" % f["i"]))
    return acts

def config_slots():
    """Slot table as the start-up program's load screen shows it, read from the game's own
    CONFIG.MOO in the run's game folder (offset 0x16: six in-use words; 0x22: six 20-byte names;
    the same layout STARMAP keeps at DG 0x77ea/0x77f6). Only in-use names are shown, up to NUL."""
    try:
        d = open(os.path.join(RUN, "c", "CONFIG.MOO"), "rb").read()
    except OSError:
        return None
    out = []
    for i in range(6):
        used = d[0x16 + 2 * i] | (d[0x17 + 2 * i] << 8)
        out.append((used != 0, d[0x22 + 20 * i: 0x36 + 20 * i].split(b"\0")[0].decode("ascii", "replace")))
    return out

def is_orion_load(mem, F):
    return mem.prog == 1 and at(F, 7, 138, 145) is not None and at(F, 7, 202, 145) is not None and any(
        f["x0"] == 130 and f["y0"] in [31 + 18 * i for i in range(6)] for f in F.values())

def screen_orionload(mem, F, g):
    """Start-up program's load screen (runtime-checked, same layout as STARMAP's smov1_f0319:
    one button per slot in use at x 130, y 31 + 18*slot, so the row gives the slot number;
    Cancel at 138,145, Load at 202,145)."""
    return screen_loadslots(mem, F, g)

MAINMENU = {127: "continue the last game (the game's automatic save)", 143: "load a saved game",
            159: "start a new game", 175: "quit to DOS"}

def is_mainmenu(mem, F):
    return mem.prog == 1 and any(f["kind"] == 7 and f["x0"] == 60 and f["y0"] in MAINMENU and f["boxed"] for f in F.values())

def screen_mainmenu(mem, F, g):
    """Start-up program's main menu (runtime-checked): four rows at y 127/143/159/175; the load row
    has no field while no save slot is in use. The menu acts on the row under the pointer; the hook
    moves the pointer to the answered field."""
    acts = []
    for f in sorted(F.values(), key=lambda f: f["y0"]):
        if f["kind"] == 7 and f["x0"] == 60 and f["y0"] in MAINMENU and f["boxed"]:
            acts.append(A(MAINMENU[f["y0"]], "ANS %d" % f["i"]))
    return acts

def screen_gamemenu(mem, F, g):
    """Game menu (smov1_f0000; runtime-checked against a screenshot): three buttons in a column
    (y 56 save, 81 load, 106 quit), three sound radio buttons at x 210 (silent, effects only, music;
    DG 0x77e4 holds the choice, 0..2), and the OK hot area at 173,134."""
    acts = []
    for y, lab in ((56, "save the game (choose a slot next)"), (81, "load a saved game (choose a slot next)"),
                   (106, "quit the game")):
        f = at(F, 0, 115, y)
        if f: acts.append(A(lab, "ANS %d" % f))
    for y, v, lab in ((56, 0, "silent"), (81, 1, "sound effects only"), (106, 2, "music and sound effects")):
        f = at(F, 3, 210, y)
        if f is not None and mem.dg(0x77e4) != v:
            acts.append(A("set the sound to %s (the game keeps it in its settings file when the menu closes)" % lab, "ANS %d" % f))
    f = at(F, 7, 173, 134)
    if f: acts.append(A("close the game menu (OK)", "ANS %d" % f))
    return acts

SOUND_WORDS = {0: "silent", 1: "sound effects only", 2: "music and sound effects"}

def slot_names(mem):
    out = []
    for i in range(6):
        raw = mem.m[mem.ds * 16 + 0x77f6 + 20 * i: mem.ds * 16 + 0x77f6 + 20 * i + 20]
        out.append((mem.dg(0x77ea + 2 * i) != 0, raw.split(b"\0")[0].decode("ascii", "replace")))
    return out

def screen_saveslots(mem, F, g):
    """Save screen (smov1_f0675; runtime-checked): six slot rows are text fields (kind 4) at
    x 149, y 35 + 18*slot; picking a row selects the slot, and clicking it naturally opens the
    game's in-place name editor, which the interface drives with plain key presses.
    Cancel (kind 7) at 138,145 and OK at 202,145. OK writes SAVEn.GAM and the slot table."""
    acts = []
    for i in range(6):
        f = at(F, 4, 149, 35 + 18 * i)
        if f:
            fl = F[f]
            cx, cy = fl["x0"] + (fl["x1"] - fl["x0"]) // 2, fl["y0"] + (fl["y1"] - fl["y0"]) // 2
            acts.append(A("choose save slot %d (keep its name)" % (i + 1), "FIELDKEEP %d %d" % (cx, cy)))
            acts.append(A("type a name for save slot %d and choose it (Enter only ends the typing; OK saves)" % (i + 1), "FIELDTEXT %d %d {t}" % (cx, cy), "text"))
    f = at(F, 7, 202, 145)
    if f: acts.append(A("save into the chosen slot (OK)", "SAVEOK %d" % f))
    f = at(F, 7, 138, 145)
    if f: acts.append(A("cancel (do not save)", "ANS %d" % f))
    return acts

def screen_loadslots(mem, F, g):
    """Load screen (smov1_f0319, from the game's code): one button per slot in use at
    x 130, y 31 + 18*slot; Cancel at 138,145 and OK at 202,145. OK loads the chosen slot."""
    acts = []
    for i in range(6):
        f = at(F, 7, 130, 31 + 18 * i) or at(F, 0, 130, 31 + 18 * i)
        if f: acts.append(A("choose saved game in slot %d" % (i + 1), "ANS %d" % f))
    f = at(F, 7, 202, 145)
    if f: acts.append(A("load the chosen saved game (OK)", "ANS %d" % f))
    f = at(F, 7, 138, 145)
    if f: acts.append(A("cancel (do not load)", "ANS %d" % f))
    return acts

def screen_explore(mem, F, g):
    acts = []
    i = at(F, 0, 0xe3, 0xa4)
    if i is not None:
        acts.append(A("close the report", "ANS %d" % i))
    i = at(F, 0, 0x10f, 0xa3)
    if i is not None:
        acts.append(A("settle it: land the colony ship here", "ANS %d" % i))
    i = at(F, 0, 0xe3, 0xa3)
    if i is not None:
        acts.append(A("do not settle (the ship stays in orbit)", "ANS %d" % i))
    return acts

def screen_landing(mem, F, g):
    return [A("skip the landing scene", "ESC"), A("let the scene play on by itself for a few seconds", "SLEEP 6000")]

def screen_newresearch(mem, F, g):
    # sm10_f09f7: pick the next project in one research area (from the game's code: the list menu,
    # rows at y = lh + lh*k + 0x29 with lh 8 or 9; project numbers in the byte list at 0xcdba).
    acts = []
    n = mem.dgu(0xcdec); area = mem.dgu(0xce16)
    lh = 8 if n > 10 else 9
    base = mem.ds * 16 + 0xcdba
    for f in sorted(F.values(), key=lambda f: f["y0"]):
        if f["kind"] != 10 or not f["en"] or not f["boxed"]:
            continue
        k, r = divmod(f["y0"] + 1 - lh - 0x29, lh)
        if r == 0 and 0 <= k < n:
            acts.append(A("choose %s project %d of %d (project number %d; %d RP)"
                          % (TECHFIELD[area] if area < 6 else "?", k + 1, n, mem.b(base + k),
                             research_cost(mem, area, mem.b(base + k))), "ANS %d" % f["i"]))
        else:
            acts.append(A("unlabelled list item at %d,%d" % (f["x0"], f["y0"]), "ANS %d" % f["i"]))
    return acts

# ---------------------------------------------------------------- space combat (overlay 5)
# Layout from the game's code (smov5_f0473 loop, with its cell meanings, fields and hover):
# stacks: near array at DGROUP word 0xd14e, 0x86 bytes each, stacks 0..[0xd136]; stack 0 is the planet
# (+0x50 = -1 when there is none). +0x42 ships, +0x44/+0x46 cell, +0x50 side (1 = computer side),
# hover numbers +0x54 and +0x5e (+0x56 is the full value; the hover marks a stack whose +0x54 < +0x56).
# table at 0xd064 [x][y] = field number of cell x,y; table at 0xd000 [x][y] = what that cell does now.
CB_STK, CB_N, CB_CUR, CB_SZ = 0xd14e, 0xd136, 0xd106, 0x86
CB_BUTTONS = ((0x129, "done: end this stack's turn"), (0x112, "wait: move this stack later in the round"),
              (0xf1, "retreat"), (0x63, "auto: let the game fight this combat"), (0x7b, "planet button: show the planet panel"),
              (0x99, "scan the opposing ships"), (0xaf, "switch which weapons fire"),
              (0xd2, "special equipment on or off"))

def combat_scan_text(mem):
    """Combat scan (the game sets DGROUP 0xd156 = 1 while it is up, 0xd188 = which side;
    from the game's code, runtime-checked against the screen).
    Passes on only what the scan page prints: per stack the design name, ship count, beam and missile
    defence, attack level, hits (and full hits), shield, damage, speed, weapons with counts and
    shots left, and up to three special systems."""
    side = mem.dg(0xd188); d138 = mem.dg(0xd138); d13a = mem.dg(0xd13a)
    first, n = (d138 + 1, d13a) if side else (1, d138)
    base = mem.ds * 16 + mem.dgu(CB_STK)
    d = lambda off: mem.dgu(off)
    L = ["Combat scan of %s (as the scan page shows it):" % ("the opposing side" if side else "your side")]
    for k in range(first, first + max(0, min(n, 15))):
        r = base + k * CB_SZ
        name = mem.m[r + 4: r + 0x3c].split(b"\0")[0].decode("ascii", "replace")
        hits, full = mem.s(r + 0x54), mem.s(r + 0x56)
        ws = []
        for l in range(4):
            a, b, c, dd = (mem.s(r + 0x62 + 8 * l + 2 * q) for q in range(4))
            if a == 0 or b == 0:
                continue
            w = "%d x %s" % (b, nstr(mem, d(0x0e70 + 48 * a)))
            if dd > -1:
                w += " (%d shots left)" % dd
            if mem.s(mem.ds * 16 + 0x0e70 + 48 * a + 0x12) == 1:
                w += " [marker: %s]" % ("lit" if c > 0 else "dim")
            ws.append(w)
        sp = [nstr(mem, d(0x43e4 + 2 * mem.s(r + o))) for o in (0x3c, 0x3e, 0x40) if o == 0x3c or mem.s(r + o)]
        L.append("  stack %d '%s', %d ships: shield %d, beam defence %d, missile defence %d, attack level %d, "
                 "hits %d%s, damage %d, speed %d; weapons: %s; specials: %s."
                 % (k, name, mem.s(r + 0x42), mem.s(r + 0x58), mem.s(r + 0x82), mem.b(r + 0x84), mem.s(r + 0x52),
                    hits, (" of %d" % full) if hits < full else "", mem.s(r + 0x5e), mem.s(r + 0x5a) - mem.s(r + 0x4c),
                    "; ".join(ws) or "none", ", ".join(x for x in sp if x) or "none"))
    return L

def combat_planet_text(mem):
    """Combat PLANET button panel (from the game's code, runtime-checked): the planet's
    name, population and factories; and, when the planet is yours or its details are shown (0xd124 = 1),
    its missile-base defences, the missile type its launchers fire and whether it has the interdictor."""
    b = mem.ds * 16 + mem.dgu(CB_STK)
    name = mem.m[b + 4: b + 0x3c].split(b"\0")[0].decode("ascii", "replace")
    L = ["Planet panel (combat): '%s', population %d, factories %d." % (name, mem.dg(0x3786), mem.dg(0x3788))]
    cur = b + mem.dg(CB_CUR) * CB_SZ
    if mem.dg(0xd124) == 1 or mem.s(b + 0x50) == mem.s(cur + 0x50):
        L.append("  Missile bases: beam defence %d, missile defence %d, attack level %d, hits %d, damage %d, shield %d; "
                 "launchers fire %s%s."
                 % (mem.s(b + 0x82), mem.b(b + 0x84), mem.s(b + 0x52), mem.s(b + 0x54), mem.s(b + 0x5e), mem.s(b + 0x58),
                    nstr(mem, mem.dgu(0x0e70 + 48 * mem.s(b + 0x62))),
                    "; the planet has the interdictor shown on the panel" if mem.dg(0xd146) else ""))
    return L

def combat_state(mem):
    base = mem.ds * 16 + mem.dgu(CB_STK)
    n = mem.dg(CB_N); cur = mem.dg(CB_CUR)
    stacks = []
    for i in range(0, max(0, min(n, 15)) + 1):
        r = base + i * CB_SZ
        side = mem.s(r + 0x50)
        if i == 0 and side == -1:
            continue
        stacks.append(dict(i=i, side=side, ships=mem.s(r + 0x42), x=mem.s(r + 0x44), y=mem.s(r + 0x46),
                           h1=mem.s(r + 0x54) - mem.s(r + 0x5e), h2=mem.s(r + 0x54),
                           damaged=mem.s(r + 0x54) < mem.s(r + 0x56)))
    cell = lambda x, y: (mem.b(mem.ds * 16 + 0xd000 + x * 8 + y) ^ 0x80) - 0x80
    fld = lambda x, y: mem.b(mem.ds * 16 + 0xd064 + x * 8 + y)
    return dict(cur=cur, stacks=stacks, cell=cell, fld=fld)

def who(s):
    if s["i"] == 0:
        return "planet"
    return "your stack" if s["side"] == 0 else "opposing stack"

def look_text(s):
    t = "%s %d at cell %d,%d" % (who(s), s["i"], s["x"], s["y"])
    if s["ships"] > 0:
        t += ": %d ship%s, hover numbers %d of %d%s" % (s["ships"], "" if s["ships"] == 1 else "s", s["h1"], s["h2"],
                                                         " (marked as damaged)" if s["damaged"] else "")
    return t

def screen_combat(mem, F, g):
    c = combat_state(mem)
    acts = []
    by_i = {s["i"]: s for s in c["stacks"]}
    for y in range(8):
        for x in range(10):
            v = c["cell"](x, y); f = c["fld"](x, y)
            if f not in F:
                continue
            if v == 1:
                acts.append(A("move the current stack to cell %d,%d" % (x, y), "ANS %d" % f))
            elif v == 30:
                acts.append(A("fire at the planet (cell %d,%d)" % (x, y), "ANS %d" % f))
            elif v > 30:
                acts.append(A("fire at opposing stack %d (cell %d,%d)" % (v - 30, x, y), "ANS %d" % f))
    for x0, lab in CB_BUTTONS:
        for f in F.values():
            if f["y0"] == 0xc1 and f["x0"] == x0:
                acts.append(A(lab, "ANS %d" % f["i"])); break
    for s in c["stacks"]:
        acts.append(A("look at %s %d (what the pointer-over panel shows)" % (who(s), s["i"]), "LOOK %d" % s["i"]))
    return acts

def screen_built(mem, F, g):
    return [A("continue", "ANS %d" % f["i"]) for f in F.values() if f["x0"] == 0 and f["y0"] == 0][:1]

def screen_tech(mem, F, g):
    # sm10_f04ee: a new-technology message; either one full-screen answer, or two buttons that each
    # lower relations with one empire by a random amount (from the game's code; what the screen says is not passed on)
    acts = []
    for f in F.values():
        if f["x0"] == 0 and f["y0"] == 0:
            acts.append(A("continue", "ANS %d" % f["i"]))
        if f["x0"] == 0x32 and f["y0"] == 0x6a:
            acts.append(A("frame empire %d for the theft (first button; lowers its relations with the robbed empire)" % mem.dg(0xce0c), "ANS %d" % f["i"]))
        if f["x0"] == 0x7a and f["y0"] == 0x6a:
            acts.append(A("frame empire %d for the theft (second button; lowers its relations with the robbed empire)" % mem.dg(0xce0a), "ANS %d" % f["i"]))
    if mem.dg(0xcdfe) != 0:
        acts.append(A("escape: frame nobody and close the message (sm10_f04ee treats -1 so)", "ESC"))
    return acts

def screen_techask(mem, F, g):
    # sm10_f16ee: a question that comes with a new technology about colony spending (buttons from the game's code;
    # its wording is shown by techask_text). Mode 0: two buttons; other modes: no change, or one of three levels.
    acts = []
    x, y = 0x96, 0x1e + 0x3c
    mode = mem.dg(0xcdea)
    if mode == 0:
        for dx, lab in ((0x12, "no: leave colony spending as it is"),
                        (0x53, "yes: apply the spending change the game offers to all colonies")):
            i = at(F, 0, x + dx, y)
            if i is not None:
                acts.append(A(lab, "ANS %d" % i))
    else:
        for dx, lab in ((0xa, "leave colony spending as it is"), (0x2a, "apply the offered change at level 25"),
                        (0x4a, "apply the offered change at level 50"), (0x6a, "apply the offered change at level 75")):
            i = at(F, 0, x + dx, y)
            if i is not None:
                acts.append(A(lab + " (question type %d)" % mode, "ANS %d" % i))
    return acts

def combatnotice_text(mem):
    """the notice before a space combat (sm8_f1030, drawn by sm8_f13c4; from the game's code).
    It draws the star's planet panel, "Space Combat", then "<attackers> attack <defenders>" by race, or a
    monster's name and "attacks" (side 6; kind DG 0xcd56, the monster at the star that holds it). The
    picture shows ship images for each side, not how many ships."""
    d = mem.ds * 16
    a, b, st, flip = mem.dg(0xcd5a), mem.dg(0xcd58), mem.dg(0xcd5c), mem.dg(0xcda8)
    first, second = (a, b) if flip == 0 else (b, a)
    nm = lambda p: "you" if p == 0 else "empire %d" % p
    race = lambda p: gt_clean(gt_cstr(mem, d + mem.w(d + 0x14e + 2 * mem.s(d + 0x786e + p * 0xdd4)), 20))
    if a == 6:
        k = 3 if mem.s(mem.farptr(0x778c) + 0x9c) == st else mem.dg(0xcd56)
        L = ["Space combat at star %d: a monster attacks %s." % (st, nm(second))]
        words = [gt_clean(gt_cstr(mem, d + {1: 0x916, 2: 0x924}.get(k, 0x931), 20)),
                 gt_clean(gt_cstr(mem, d + 0x93c, 10)), race(second) + "s"]
    else:
        L = ["Space combat at star %d: %s attack%s %s (the notice names the races; the picture shows each "
             "side's ship images but no counts)." % (st, nm(first), "" if first == 0 else "s", nm(second))]
        words = [race(first) + "s", gt_clean(gt_cstr(mem, d + 0x944, 10)), race(second) + "s"]
    return L + [GT_HEAD] + gt_lines([planet_panel_gt(mem, st), gt_clean(gt_cstr(mem, d + 0x909, 20)) + ": " + " ".join(words)])

def screen_combatnotice(mem, F, g):
    # sm8_f1030: notice before a combat; one button at 0xe3,0xa3 (from the game's code), then the combat itself
    i = at(F, 0, 0xe3, 0xa3)
    return [A("continue to the combat", "ANS %d" % i)] if i is not None else []

# ---------------------------------------------------------------- the player's own ship chart (copy check)
# The copy check shows one ship picture and eight names, and asks which name is the pictured ship; the
# answer is on the ship chart printed with the game. The GOG release puts that chart in the game folder as
# ReferenceCard.pdf. When that file is there, this reads it while you play, the way you would: it finds
# each picture on the chart and the name printed beside it, looks at the picture the game is showing (a
# screenshot of the game screen), finds the chart picture that looks most like it, and passes on that
# chart's name for it. Nothing from the chart is stored or logged, and this program holds no ship names;
# without the chart file the ship is left unnamed. It needs pdftotext and pdftoppm (poppler-utils).
import difflib, math, re as _re, shutil, subprocess, tempfile, zlib

CHART_NAMES = ("ReferenceCard.pdf",)
CHART_PIC = (208, 23, 256, 47)    # where the copy check draws its ship picture (x0, y0, x1, y1; from the game's code)
CHART_MAX_DIFF = 56               # largest mean colour difference (0..255) still taken as a match
CHART_MIN_GAP = 12                # the best match must beat the next one by at least this much
CHART_SHAPE = 60                  # points added per unit of difference between the width and height scale
                                  # factors (log ratio), so a chart picture of another shape loses to one
                                  # of the same shape even when the colours alone are close


def chart_path():
    p = os.environ.get("MOO_CHART")
    if p:
        return p if os.path.isfile(p) else None
    try:
        names = os.listdir(GAME)
    except OSError:
        return None
    for n in names:
        if n.lower() in [c.lower() for c in CHART_NAMES]:
            return os.path.join(GAME, n)
    return None


def _ppm(path):
    d = open(path, "rb").read()
    tok, i = [], 0
    while len(tok) < 4:
        while d[i:i + 1].isspace(): i += 1
        if d[i:i + 1] == b"#":
            while d[i:i + 1] not in (b"\n", b""): i += 1
            continue
        j = i
        while not d[j:j + 1].isspace(): j += 1
        tok.append(d[i:j]); i = j
    if tok[0] != b"P6" or tok[3] != b"255":
        raise ValueError("not an 8-bit P6 picture")
    w, h = int(tok[1]), int(tok[2]); i += 1
    px = d[i:i + 3 * w * h]
    return w, h, [tuple(px[k:k + 3]) for k in range(0, len(px), 3)]


def _png(path):
    """Decode the 8-bit, non-interlaced palette or RGB PNG files that DOSBox writes."""
    d = open(path, "rb").read()
    if d[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG file")
    i, idat, pal = 8, b"", None
    while i < len(d):
        n = struct.unpack(">I", d[i:i + 4])[0]; t = d[i + 4:i + 8]; c = d[i + 8:i + 8 + n]; i += 12 + n
        if t == b"IHDR":
            w, h, depth, ctype, _, _, inter = struct.unpack(">IIBBBBB", c)
        elif t == b"PLTE":
            pal = [tuple(c[k:k + 3]) for k in range(0, len(c), 3)]
        elif t == b"IDAT":
            idat += c
    if depth != 8 or inter or ctype not in (2, 3):
        raise ValueError("unsupported PNG layout")
    bpp = 3 if ctype == 2 else 1
    raw = zlib.decompress(idat); stride = w * bpp; out = []; prev = bytearray(stride); k = 0
    for _ in range(h):
        f = raw[k]; line = bytearray(raw[k + 1:k + 1 + stride]); k += 1 + stride
        for x in range(stride):
            a = line[x - bpp] if x >= bpp else 0; b = prev[x]; cc = prev[x - bpp] if x >= bpp else 0
            if f == 1: line[x] = (line[x] + a) & 255
            elif f == 2: line[x] = (line[x] + b) & 255
            elif f == 3: line[x] = (line[x] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - cc; pa, pb, pc = abs(p - a), abs(p - b), abs(p - cc)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else cc)) & 255
        out += [tuple(line[x:x + 3]) for x in range(0, stride, 3)] if bpp == 3 else [pal[v] for v in line]
        prev = line
    return w, h, out


def _sprite(w, px, box, dark=60):
    """Bounding box and pixels of whatever is not near-black inside box."""
    x0, y0, x1, y1 = box
    pts = [(x, y) for y in range(y0, y1) for x in range(x0, x1) if max(px[y * w + x]) >= dark]
    if not pts:
        return None
    a0 = min(p[0] for p in pts); a1 = max(p[0] for p in pts) + 1
    b0 = min(p[1] for p in pts); b1 = max(p[1] for p in pts) + 1
    return a1 - a0, b1 - b0, [px[y * w + x] for y in range(b0, b1) for x in range(a0, a1)]


def _shrink(sw, sh, spx, tw, th):
    """Area-average a sw x sh picture down (or up) to tw x th."""
    out = []
    for ty in range(th):
        ya, yb = ty * sh / th, (ty + 1) * sh / th
        for tx in range(tw):
            xa, xb = tx * sw / tw, (tx + 1) * sw / tw
            acc = [0.0, 0.0, 0.0]; wt = 0.0
            for y in range(int(ya), min(sh, int(yb) + 1)):
                fy = min(yb, y + 1) - max(ya, y)
                if fy <= 0: continue
                for x in range(int(xa), min(sw, int(xb) + 1)):
                    fx = min(xb, x + 1) - max(xa, x)
                    if fx <= 0: continue
                    p = spx[y * sw + x]; f = fx * fy; wt += f
                    acc[0] += p[0] * f; acc[1] += p[1] * f; acc[2] += p[2] * f
            out.append(tuple(v / wt for v in acc) if wt else (0, 0, 0))
    return out


def chart_read(pdf):
    """The chart's pictures and the labels printed beside them, read from the player's own file into
    memory only. Returns a list of (label, sprite) or raises RuntimeError with a plain reason."""
    if not (shutil.which("pdftotext") and shutil.which("pdftoppm")):
        raise RuntimeError("reading it needs pdftotext and pdftoppm (poppler-utils), which were not found")
    tmp = tempfile.mkdtemp(prefix="moochart-")
    try:
        txt = subprocess.run(["pdftotext", "-f", "1", "-l", "1", "-raw", "-bbox", pdf, "-"],
                             capture_output=True, text=True, timeout=60).stdout
        subprocess.run(["pdftoppm", "-f", "1", "-l", "1", "-r", "72", pdf, os.path.join(tmp, "p")],
                       capture_output=True, timeout=60)
        pp = [f for f in os.listdir(tmp) if f.endswith(".ppm")]
        if not pp:
            raise RuntimeError("its page could not be drawn")
        W, H, P = _ppm(os.path.join(tmp, pp[0]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # labels: the page's text, glyph by glyph in drawing order, joined into words on one line
    labs = []
    for m in _re.finditer(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>', txt):
        x0, y0, x1, y1 = map(float, m.groups()[:4]); ch = m.group(5)
        L = labs[-1] if labs else None
        if L and abs(L["y0"] - y0) < 1.5 and -1 < x0 - L["last"] < 24:
            if ch[:1].isupper() and L["text"][-1:].islower():
                L["text"] += " "
            L["text"] += ch; L["x1"] = x1; L["last"] = x0
        else:
            labs.append(dict(text=ch, x0=x0, y0=y0, x1=x1, y1=y1, last=x0))
    # pictures: dark boxes that interrupt the chart's light background
    light = lambda p: p[0] > 170 and p[1] > 150 and p[2] < 150
    cols = [x for x in range(W) if sum(light(P[y * W + x]) for y in range(H)) >= 8]
    rows = [y for y in range(H) if sum(light(P[y * W + x]) for x in range(W)) >= 8]
    if not cols or not rows:
        raise RuntimeError("its layout was not recognised")
    X0, X1, Y0, Y1 = min(cols), max(cols), min(rows), max(rows)
    mask = bytearray(W * H)
    for y in range(Y0, Y1 + 1):
        for x in range(X0, X1 + 1):
            if not light(P[y * W + x]): mask[y * W + x] = 1
    boxes = []
    for start in range(W * H):
        if mask[start] != 1: continue
        st = [start]; mask[start] = 2; x0 = x1 = start % W; y0 = y1 = start // W
        while st:
            k = st.pop(); a, b = k % W, k // W
            x0 = min(x0, a); x1 = max(x1, a); y0 = min(y0, b); y1 = max(y1, b)
            for n in (k + 1 if a + 1 < W else -1, k - 1 if a else -1, k + W if b + 1 < H else -1, k - W if b else -1):
                if n >= 0 and mask[n] == 1:
                    mask[n] = 2; st.append(n)
        w, h = x1 - x0 + 1, y1 - y0 + 1
        parts = max(1, round(h / w)) if 40 <= w <= 90 else 0
        for i in range(parts):   # boxes that touch with no gap between them come out as one tall piece
            a0 = y0 + h * i // parts; a1 = y0 + h * (i + 1) // parts
            if 40 <= a1 - a0 <= 90:
                boxes.append((x0, a0, x1 + 1, a1))
    cells = []
    for L in labs:
        cy = (L["y0"] + L["y1"]) / 2
        near = [b for b in boxes if b[2] <= L["x0"] + 2 and L["x0"] - b[2] < 60 and b[1] - 8 <= cy <= b[3] + 8]
        if len(near) == 1:
            b = near[0]; sp = _sprite(W, P, (b[0] + 2, b[1] + 2, b[2] - 2, b[3] - 2))
            if sp: cells.append((L["text"], sp))
    if len(cells) < 8:
        raise RuntimeError("too few pictures with names were found on it")
    return cells


def chart_shot(timeout=6):
    """A fresh screenshot of the game screen, through the hook's SHOT command, read and then deleted."""
    d = os.path.join(RUN, "shots")
    before = set(os.listdir(d)) if os.path.isdir(d) else set()
    send(["SHOT"])
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(0.3)
        new = [f for f in (os.listdir(d) if os.path.isdir(d) else []) if f not in before and f.lower().endswith(".png")]
        if new:
            p = os.path.join(d, new[0]); time.sleep(0.3)
            try:
                return _png(p)
            finally:
                os.remove(p)
    return None


def _norm(s):
    return "".join(c for c in s.upper() if c.isalnum())


def chart_score(cell, sprite):
    """How unlike the game's picture one chart picture is: the mean colour difference (0..255) after scaling
    the chart picture to the game picture's size, plus CHART_SHAPE times the difference between the width and
    height scale factors, so that a picture squeezed or stretched to fit is not taken for the right one."""
    cw, ch, cp = cell
    gw, gh, gp = sprite
    a = _shrink(cw, ch, cp, gw, gh)
    diff = sum(abs(p[i] - q[i]) for p, q in zip(a, gp) for i in range(3)) / (3.0 * len(a))
    return diff + CHART_SHAPE * abs(math.log((cw / float(gw)) / (ch / float(gh))))


def chart_match(cells, sprite):
    """The label of the chart picture that is clearly most like the game's picture, or None when none is
    close enough (CHART_MAX_DIFF) or none is clearly ahead of the next (CHART_MIN_GAP)."""
    if not cells:
        return None
    score = sorted((chart_score(c, sprite), lab) for lab, c in cells)
    if score[0][0] > CHART_MAX_DIFF or (len(score) > 1 and score[1][0] - score[0][0] < CHART_MIN_GAP):
        return None
    return score[0][1]


def chart_identify(choices):
    """(found, words): words are plain lines for the player; found is (chart label, choice number) or None.
    choices are the eight names the game screen offers, in choice order."""
    pdf = chart_path()
    if not pdf:
        return None, ["No ship chart file (ReferenceCard.pdf) is in your game folder, so the pictured ship is not "
                      "named here; look it up on your own printed or PDF chart (the game screen shows the picture)."]
    try:
        cells = chart_read(pdf)
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as e:
        return None, ["Your ship chart file is there, but %s, so the pictured ship is not named here." % e]
    shot = chart_shot()
    if not shot:
        return None, ["No screenshot of the game screen came back, so the pictured ship is not named here."]
    gw_, gh_, gpx = shot
    g = _sprite(gw_, gpx, CHART_PIC)
    if not g:
        return None, ["No ship picture was seen on the game screen, so it is not named here."]
    best = chart_match(cells, g)
    if best is None:
        return None, ["No picture on your ship chart matched the game's picture clearly enough (the pointer may "
                      "be over it), so the pictured ship is not named here."]
    sims = sorted(((difflib.SequenceMatcher(None, _norm(best), _norm(c)).ratio(), k) for k, c in enumerate(choices, 1)), reverse=True)
    if not sims or sims[0][0] < 0.75 or (len(sims) > 1 and sims[1][0] > sims[0][0] - 0.1):
        return (best, None), ["Your ship chart's picture that matches the game's is labelled with a name that is not "
                              "clearly one of the choices, so no choice is named."]
    return (best, sims[0][1]), ["Your ship chart names the pictured ship (below, as game text); pick that choice."]


def copycheck_text(mem, F):
    """The copy check (smov12_f2c17, from the game's code) picks one of 40 ships (DG 0xd4ce), draws its picture
    with a "Pages a-b" hint (DG 0xd506 and 0xd504) and offers 8 names (ships DG 0xd4ba[0..7], name table
    DS 0x444a) at x = 0x75 + 0x48 * (i / 4), y = 0x3e + 0x13 * (i % 4). The names and the hint are what the
    screen shows. Which name is the pictured ship comes only from the player's own chart file, read by
    chart_identify above; this program holds no names, and without the chart file nothing is named.
    Everything here is game text (stdout only, never logged); the choice still goes by the SECRET channel."""
    d = mem.ds * 16
    nm = lambda k: gt_clean(gt_cstr(mem, d + mem.w(d + 0x444a + 2 * k), 20)) if 0 <= k < 40 else "?"
    ch = [f for f in sorted(F.values(), key=lambda f: f["i"]) if f["boxed"] and f["kind"] in (0, 5, 7)]
    pos = {(0x75 + 0x48 * (i // 4), 0x3e + 0x13 * (i % 4)): i for i in range(8)}
    names = []
    for f in ch:
        i = pos.get((f["x0"], f["y0"]))
        names.append(nm(mem.dg(0xd4ba + 2 * i)) if i is not None else "")
    words = ["choice %d: %s" % (k, n or "(not a name box)") for k, n in enumerate(names, 1)]
    T = ["%s %d-%d" % (gt_clean(gt_cstr(mem, d + 0x4a07, 10)), mem.dg(0xd506), mem.dg(0xd504)), "; ".join(words)]
    found, L = chart_identify(names)
    if found and found[1]:
        T.append("Your chart's name for the pictured ship: %s (choice %d)" % found)
    elif found:
        T.append("Your chart's name for the matching picture: %s" % found[0])
    return L + [GT_HEAD] + gt_lines(T)

def screen_copycheck(mem, F, g):
    # smov12_f2c17: the game's manual-lookup copy check. Answered only through
    # the hook's SECRET side channel, so the answer never reaches cmd.txt, the session log or the
    # hook log. Choices are listed by on-screen position only; the player reads the question on the
    # game screen and the printed reference card, never from this interface or the game's data.
    ch = [f for f in sorted(F.values(), key=lambda f: f["i"]) if f["boxed"] and f["kind"] in (0, 5, 7)]
    acts = []
    if ch:
        desc = "; ".join("%d at %d,%d" % (k, f["x0"], f["y0"]) for k, f in enumerate(ch, 1))
        acts.append(A("answer the copy check: give the choice number 1..%d (%s); the choice is sent privately and never logged"
                      % (len(ch), desc), "SECRET", "secret"))
    return acts

def screen_news(mem, F, g):
    return [A("continue (any answer ends it)", "ESC")]


# ---------------------------------------------------------------- game text read at runtime
# some screens carry their meaning only in words (event news, help pages,
# colony notices). Those words are read from the player's own running game, shown live, and never
# written to any log: every such line starts with GT_MARK, so a sweep can prove that no package holds one.
# MOO_NO_GAMETEXT=1 leaves them out (for runs whose screen output is kept, such as audit logs).
GT_MARK = "  |"
GT_HEAD = "Game text on this screen (read from your game as it runs; never logged):"
GT_OFF = os.environ.get("MOO_NO_GAMETEXT") == "1"

def gt_clean(b):
    """Bytes the game draws -> plain text: printable ASCII kept, anything else (font and colour
    codes, line breaks) becomes a space; runs of spaces folded."""
    t = "".join(chr(c) if 32 <= c < 127 else " " for c in b)
    return re.sub(r" +", " ", t).strip()

def gt_cstr(mem, lin, n=400):
    return mem.m[lin:lin + n].split(b"\0")[0]

def gt_lines(texts, width=100):
    """Wrap each text into marked lines. Returns [] when MOO_NO_GAMETEXT=1."""
    if GT_OFF:
        return ["(game text left out: MOO_NO_GAMETEXT=1)"]
    L = []
    for t in texts:
        if not t:
            continue
        words, line = t.split(" "), ""
        for w in words:
            if line and len(line) + 1 + len(w) > width:
                L.append(GT_MARK + " " + line); line = w
            else:
                line = (line + " " + w) if line else w
        if line:
            L.append(GT_MARK + " " + line)
    return L

def help_text(mem):
    """Help page (sm46_f000a, the only caller of the any-key wait in the game's code): it loads one HELP.LBX
    record into DG 0xde24 and draws a title (+0xbc) and body (+0xe4); then, when +0x10 < 3, up to nine
    more text items (+0x380, 0x46 bytes each), else a second titled box (+0x21e, +0x246). +0x5f6 names
    a following page (from the game's code; runtime-checked against a screenshot)."""
    r = mem.ds * 16 + 0xde24
    texts = [gt_clean(gt_cstr(mem, r + 0xbc, 0x28)), gt_clean(gt_cstr(mem, r + 0xe4, 0x13a))]
    if mem.s(r + 0x10) < 3:
        texts += [gt_clean(gt_cstr(mem, r + 0x380 + i * 0x46, 0x46)) for i in range(9)]
    else:
        texts += [gt_clean(gt_cstr(mem, r + 0x21e, 0x28)), gt_clean(gt_cstr(mem, r + 0x246, 0x13a))]
    L = [GT_HEAD] + gt_lines(texts)
    if mem.s(r + 0x5f6) != 0:
        L.append("Another page of these notes follows after this one.")
    return L

def news_text(mem, g):
    """Galaxy status report / event news (smov21_f02c6). smov21_f0800 builds the message from its
    template into DG 0xde24 before the screen waits; message 20 (rankings) also fills a ranked list of
    DG 0xcd38 race names at DG 0xe20c + 100*i (from the game's code; runtime-checked against a screenshot)."""
    d = mem.ds * 16
    kind, var = mem.dg(0xcd42), mem.dg(0xcd44)
    L = ["News item %d, variant %d (the screen shows an announcer and a picture with the words below)." % (kind, var)]
    texts = [gt_clean(gt_cstr(mem, d + 0xde24))]
    if kind == 20:
        n = max(0, min(mem.dg(0xcd38), 6))
        texts += ["%d. %s" % (i + 1, gt_clean(gt_cstr(mem, d + 0xe20c + 100 * i, 30))) for i in range(n)]
    L.append(GT_HEAD)
    L += gt_lines(texts)
    return L

def colony_notice_text(mem):
    """Colony notice on the star map. While the count at game record +0x2f6 is not 0,
    the star map's draw (smov14_f18d9) calls the notice box (smov15_f1b67 via x0258_0043), which writes
    the first notice's sentence into DG 0xde24 on every redraw and draws it; the next one shows after
    this one is dismissed. Kinds +0x30c: 0 industry maximum reached, 1 population maximum reached,
    2 terraformed, 3 stargate built, 4 planetary shield built (from the game's code; strings STARMAP DG 0x53bd on)."""
    if mem.s(mem.farptr(0x778c) + 0x2f6) == 0:
        return []
    L = ["The notice boxes show one notice at a time; the next shows after this one is dismissed."]
    t = gt_clean(gt_cstr(mem, mem.ds * 16 + 0xde24))
    if t:
        # smov15_f1e61 draws a second box under it with the fixed sentence at DG 0x5503
        L += [GT_HEAD] + gt_lines([t, gt_clean(gt_cstr(mem, mem.ds * 16 + 0x5503, 80))])
    else:
        L.append("(its words were not ready in this snapshot; look again)")
    return L

TECHASK_PARTS = {0: (0xc5d, 0xc6d), 1: (0xc5d, 0xcd2, 0xce0), 2: (0xc5d, 0xcd2, 0xd2a, 0xd51), 3: (0xc5d, 0xcd2, 0xd7f),
                 4: (0xc5d, 0xcd2, 0xdc9, 0xd51), 5: (0xc5d, 0xcd2, 0xe03, 0xd51)}

def techask_text(mem):
    """New-technology spending question (sm10_f16ee). Its draw routine (sm10_f1a01) joins fixed words from
    STARMAP's data by question type (DG 0xcdea) into a buffer on the stack and prints them; the same words
    are joined here from the running game's data (from the game's code)."""
    parts = TECHASK_PARTS.get(mem.dg(0xcdea))
    if not parts:
        return []
    t = gt_clean(b"".join(gt_cstr(mem, mem.ds * 16 + o, 120) for o in parts))
    return [GT_HEAD] + gt_lines([t])

_TECHLBX = None

def tech_words(area, num):
    """(name, description) of project NUM in research AREA (0 computers .. 5 weapons), read from the
    player's own RESEARCH.LBX at run time: record 1 holds names (offset table in record 0, 300 entries of
    6 bytes, name offset at +4 counted from record 1's 4-byte header), record 2 holds 300 descriptions of
    0xc3 bytes after a 4-byte header. Entry index = area*50 + num - 1 (runtime-checked against
    the new-technology screen). Returns (b"", b"") if the file cannot be read."""
    global _TECHLBX
    try:
        if _TECHLBX is None:
            d = open(os.path.join(GAME, "RESEARCH.LBX"), "rb").read()
            o = [int.from_bytes(d[8 + 4 * i:12 + 4 * i], "little") for i in range(4)]
            _TECHLBX = (d[o[0]:o[1]], d[o[1]:o[2]], d[o[2]:o[3]])
        r0, r1, r2 = _TECHLBX
        i = area * 50 + num - 1
        if not (0 <= area < 6 and 1 <= num <= 50):
            return b"", b""
        off = int.from_bytes(r0[4 + 6 * i + 4:4 + 6 * i + 6], "little")
        name = r1[4 + off:4 + off + 40].split(b"\0")[0] if r0[4 + 6 * i] != 0xff else b""
        desc = r2[4 + 0xc3 * i:4 + 0xc3 * (i + 1)].split(b"\0")[0]
        return name, desc
    except (OSError, ValueError):
        return b"", b""

def newresearch_text(mem):
    """Choose-next-research list (sm10_f09f7): names of the listed projects (numbers in the byte list at
    DG 0xcdba, count DG 0xcdec, area DG 0xce16), as the list on screen shows them."""
    n = max(0, min(mem.dgu(0xcdec), 20)); area = mem.dgu(0xce16)
    rows = []
    for k in range(n):
        num = mem.b(mem.ds * 16 + 0xcdba + k)
        nm, ds = tech_words(area, num)
        rows.append("%d. %s (%d RP): %s" % (k + 1, gt_clean(nm) or "(name not read)", research_cost(mem, area, num), gt_clean(ds)))
    if not rows:
        return []
    L = ["Choose the next %s project. The list on screen names the projects and shows the highlighted one's"
         " description and research cost in RP; each is given here:" % (TECHFIELD[area] if 0 <= area < 6 else "?")]
    L += ["  %d. project %d: %d RP" % (k + 1, mem.b(mem.ds * 16 + 0xcdba + k), research_cost(mem, area, mem.b(mem.ds * 16 + 0xcdba + k)))
          for k in range(n)]
    return L + [GT_HEAD] + gt_lines(rows)

def research_cost(mem, area, num):
    """Research cost in RP as the choose-next list prints it (sm10_f1153, from the game's code):
    num*num * DG long table 0xa1e[difficulty DG 0xcb88] * DG byte table 0xa32[race of empire 0][area]
    / 100 / 10 * 10."""
    d = mem.ds * 16
    diff = mem.dg(0xcb88); race = mem.dg(0x786e)
    if not (0 <= diff < 5 and 0 <= race < 10 and 0 <= area < 6):
        return 0
    m = mem.dgu(0xa1e + 4 * diff) | (mem.dgu(0xa20 + 4 * diff) << 16)
    f = mem.b(d + 0xa32 + 6 * race + area)
    f = f - 256 if f > 127 else f
    return int(int(int(num * num * m * f / 100) / 10) * 10) if True else 0

def newtech_text(mem):
    """New-technology message (sm10_f04ee). Its draw (sm10_f0c74) builds the headline on the stack by
    message kind DG 0xce0e from fixed words, race names (table DG 0x14e, race of empire i at DG word
    0x786e + 0xdd4*i), area names (table DG 0x162, area DG 0xce16) and star names; the same headline is
    rebuilt here. For kinds other than 3 it then loads the technology's description into DG 0xde24 and
    prints it, on every redraw. The name line it draws before that (project DG 0xce14) is read from
    RESEARCH.LBX by tech_words (from the game's code; runtime-checked against a screenshot)."""
    d = mem.ds * 16
    def S(o): return gt_cstr(mem, d + o, 80)
    def P(tab, i): return S(mem.w(d + tab + 2 * i)) if 0 <= i < 10 else b"?"
    def race(e): return P(0x14e, mem.dg(0x786e + 0xdd4 * e))
    def star(n):
        return gt_cstr(mem, mem.farptr(0xcb72) + 0xb8 * n, 15) if 0 <= n < 108 else b"?"
    kind, e, area = mem.dg(0xce0e), mem.dg(0xce12), mem.dg(0xce16)
    if kind == 0:
        h = race(0) + S(0xacc) + P(0x162, area) + S(0xae3)
    elif kind == 1:
        h = race(0) + S(0xaf1) + star(e)
    elif kind == 2:
        h = (S(0xb1b) + star(e) + S(0xb35)) if e > 0 else S(0xb3f) if e == -1000 else (S(0xb62) + star(-e) + S(0xb35))
    elif kind == 3:
        h = S(0xb81)
    elif kind == 4:
        h = race(e) + S(0xbb9) + P(0x162, area) + S(0xbd3)
    else:
        return []
    texts = [gt_clean(h)]
    if kind != 3:
        texts.append(gt_clean(tech_words(area, mem.dg(0xce14))[0]).upper())
        texts.append(gt_clean(gt_cstr(mem, d + 0xde24)))
    L = [GT_HEAD] + gt_lines(texts)
    if kind != 3:
        L.append("(The screen also shows a picture of the technology.)")
    if mem.dg(0xcdfe) != 0:
        # sm10_f0f87 (from the game's code; runtime-checked against a screenshot): the frame panel over the message, with
        # the fixed sentence at DG 0xbdc, the prompt at DG 0xc13 and the two race names on the buttons
        L.append("Your spies can frame another empire for this theft: empire %d (first button) or empire %d (second)."
                 " The robbed empire is %d." % (mem.dg(0xce0c), mem.dg(0xce0a), mem.dg(0xd51e)))
        if not GT_OFF:
            pl = lambda e: race_name(mem, e) + gt_clean(gt_cstr(mem, d + 0xbda, 4))
            L += gt_lines([gt_clean(gt_cstr(mem, d + 0xbdc, 80)), gt_clean(gt_cstr(mem, d + 0xc13, 40))
                           + " " + pl(mem.dg(0xce0c)) + " / " + pl(mem.dg(0xce0a))])
    return L

def nebula_text(mem, g):
    """Nebulae. Count DG 0xcc7e; each nebula's picture corner DG 0xcc6e/0xcc66 and four
    boxes x0 0xcc46, x1 0xcc26, y0 0xcc06, y1 0xcbe6 (galaxy units, 4 words per nebula). The star map
    and galaxy overview draw the nebula picture; smov8_f0f61 tests a point against the boxes, and the
    turn's movement (sm3_f0a96) skips every second movement step of a fleet inside one, so ships there move
    more slowly. Stars listed are those whose position lies in a box, as the picture covers them."""
    n = mem.dg(0xcc7e)
    if n <= 0:
        return ["Nebulae: none on this map."]
    n = min(n, 4)
    L = ["Nebulae drawn on the map (a fleet inside one moves about half as far each turn):"]
    for i in range(n):
        bx = [(mem.dg(0xcc46 + 8 * i + 2 * j), mem.dg(0xcc26 + 8 * i + 2 * j),
               mem.dg(0xcc06 + 8 * i + 2 * j), mem.dg(0xcbe6 + 8 * i + 2 * j)) for j in range(4)]
        inside = [s["n"] for s in g["stars"] if any(a <= s["x"] <= b and c <= s["y"] <= d for a, b, c, d in bx)]
        L.append("  nebula %d: covers about x %d to %d, y %d to %d (parts: %s); stars inside: %s" % (
            i + 1, min(b[0] for b in bx), max(b[1] for b in bx), min(b[2] for b in bx), max(b[3] for b in bx),
            "; ".join("x %d-%d y %d-%d" % b for b in bx), ", ".join(map(str, inside)) or "none"))
    return L

# ---------------------------------------------------------------- more game screens
def fleetlist_rows(mem):
    n = max(0, min(mem.dg(0xd4d8), 360))
    d = mem.ds * 16
    rows = []
    for k in range(n):
        transit = mem.b(d + 0xe5f4 + k) != 0
        star = mem.b(d + 0xe7e8 + k)
        fl = mem.dg(0xe018 + 2 * k)
        rows.append((transit, star, fl))
    return rows

def screen_fleetlist(mem, F, g):
    """Fleet list (smov12_f0cd6, code 3; runtime-checked at turn 120 against a screenshot).
    OK 268,181 returns to the map. The two other buttons on its bottom row (design list at 180,181
    and scrap at 224,181, then a design column to scrap) are handled too.
    Rows: hot areas at 5, 15+33*i, five per page; a row opens the orbit panel (code 12) or the
    fleet-in-flight panel (code 14). Page buttons at 307,24 and 307,156 when there is more."""
    acts = []
    rows = fleetlist_rows(mem); top = mem.dg(0x43e0)
    for i in range(5):
        f = at(F, 7, 5, 15 + 33 * i)
        if f is not None and top + i < len(rows):
            tr, star, fl = rows[top + i]
            acts.append(A("open row %d: %s" % (top + i + 1, ("fleet %d in flight to star %d" % (fl, star)) if tr else ("ships in orbit at star %d" % star)), "ANS %d" % f))
    f = at(F, 0, 0x133, 0x18)
    if f is not None: acts.append(A("page up (previous five rows)", "ANS %d" % f))
    f = at(F, 0, 0x133, 0x9c)
    if f is not None: acts.append(A("page down (next five rows)", "ANS %d" % f))
    f = at(F, 0, 0x10c, 0xb5)
    if f is not None: acts.append(A("close the fleet list (OK)", "ANS %d" % f))
    # from the game's code (smov12_f0cd6), runtime-checked: 180,181 opens the design list (code 15);
    # 224,181 (only with more than one design) turns on scrap mode, where each design column
    # (hot area at 48+44*i, 0) asks to scrap that design (code 16, back to the fleet list).
    f = at_any(F, 0xb4, 0xb5)
    if f is not None: acts.append(A("view your ship designs (picking one there asks to scrap it)", "ANS %d" % f))
    f = at_any(F, 0xe0, 0xb5)
    if f is not None: acts.append(A("scrap mode: then pick a design column", "ANS %d" % f))
    if mem.dg(0xd4b4) == 1:
        for i in range(min(mem.dg(0x7c0e), 6)):
            f = at(F, 7, i * 0x2c + 0x30, 0)
            if f is not None: acts.append(A("scrap design %d (asks you to confirm)" % (i + 1), "ANS %d" % f))
    return acts

def screen_galaxy(mem, F, g):
    """Galaxy overview (smov8_f0000, code 4; runtime-checked at turn 120 against a screenshot).
    Three view buttons (radio, kind 3) at 246,27 / 246,47 / 246,67 pick colonies / environments /
    minerals; OK at 246,181 closes; each star is a hot area (DG 0xd192 per star) that selects that
    star and closes the overview."""
    acts = []
    for y, mode, lab in ((27, 0, "colonies"), (47, 1, "environments"), (67, 2, "minerals")):
        f = at(F, 3, 246, y)
        if f is not None and mem.dg(0xd1a8) != mode:
            acts.append(A("show the %s view" % lab, "ANS %d" % f))
    for k in range(g["nstars"]):
        i = mem.dg(0xd192 + 2 * k) if False else None
    # star hot areas, matched by position to each star (x = 224*x/W + 7 style map scale)
    W, H = mem.dg(0xcb7e), mem.dg(0xcb7c)
    for st in g["stars"]:
        x = 224 * st["x"] // W + 7 if W else -1
        y = 185 * st["y"] // H + 7 if H else -1
        for f in F.values():
            if f["kind"] == 7 and f["boxed"] and abs(f["x0"] - (x - 3)) <= 4 and abs(f["y0"] - (y - 3)) <= 4:
                acts.append(A("select star %d and close the overview" % st["n"], "ANS %d" % f["i"]))
                break
    f = at(F, 0, 246, 181)
    if f is not None: acts.append(A("close the overview (OK)", "ANS %d" % f))
    return acts

def galaxy_text(mem, g):
    """What the galaxy overview draws (from the game's code), in our words; positions in galaxy units."""
    mode = mem.dg(0xd1a8)
    L = ["Galaxy overview, %s view (what the map draws):" % {0: "colonies", 1: "environments", 2: "minerals"}.get(mode, "?")]
    pl = mem.farptr(PL); so = mem.farptr(0x772e)
    tech = mem.dg(0x7b7a)
    for st in g["stars"]:
        r = pl + st["n"] * PL_SZ
        scanned = mem.s(r + 0x88) != 0
        owner = mem.s(r + 0x36) if scanned else mem.s(so + 2 * st["n"])
        parts = []
        if owner != -1:
            parts.append("flag of %s" % ("yours" if owner == 0 else "empire %d" % owner))
        if scanned:
            here = []
            for e in range(max(0, min(g["nemp"], 6))):
                er = mem.ds * 16 + EMP + e * 0xdd4
                nd = mem.s(er + 0x3a0)
                if sum(mem.w(er + 0x3ae + (st["n"] * 12 + d) * 2) for d in range(max(0, min(nd, 6)))):
                    here.append("you" if e == 0 else "empire %d" % e)
            if here:
                parts.append("ship marks for " + ", ".join(here))
        if mode == 1 and st["explored"]:
            env = mem.s(r + 0x20)
            parts.append("planet class %d, %s" % (env, "settleable with your technology" if env >= tech and env != 0 else "not settleable yet"))
        if mode == 2 and st["explored"] and mem.s(r + 0x28) != 2:
            parts.append(MINERAL.get(mem.s(r + 0x28), "mineral grade %d" % mem.s(r + 0x28)))
        if mode != 0 and not st["explored"]:
            parts.append("unexplored (drawn grey)")
        if parts:
            L.append("  star %d at %d,%d: %s" % (st["n"], st["x"], st["y"], "; ".join(parts)))
    fl = mem.farptr(FL)
    for k in range(max(0, min(g["nfleets"], 260))):
        r = fl + k * FL_SZ
        if mem.s(r + 0x16) != 0:
            o = mem.s(r)
            L.append("  fleet mark at %d,%d: %s" % (mem.s(r + 2), mem.s(r + 4), "yours" if o == 0 else "empire %d" % o))
    tr = mem.farptr(TR)
    for k in range(max(0, min(g["ntrans"], 100))):
        r = tr + k * TR_SZ
        if mem.s(r + 0xa) != 0:
            o = mem.s(r)
            L.append("  transport mark at %d,%d: %s" % (mem.s(r + 2), mem.s(r + 4), "yours" if o == 0 else "empire %d" % o))
    # nebulae: drawn here too; listed once, in the snapshot above (nebula_text)
    if mode == 0:
        ev = mem.farptr(0x778c)
        L.append("  key lists: you" + "".join(", empire %d" % e for e in range(1, max(1, min(g["nemp"], 6))) if mem.s(ev + 0xa0 + 2 * e) != -1))
    return L

def screen_closeup(mem, F, g):
    """Planet close-up (smov8_f0fe4, code 11): one full-screen hot area closes it (runtime-checked)."""
    f = at(F, 7, 0, 0)
    return [A("close the close-up", "ANS %d" % f)] if f is not None else []

def closeup_text(mem, g):
    """What the planet close-up draws (from the game's code), in our words."""
    k = g["sel"]
    if not 0 <= k < len(g["stars"]):
        return []
    r = mem.farptr(PL) + k * PL_SZ
    env = mem.s(r + 0x20)
    seen = mem.s(mem.farptr(0x772e) + 2 * k)
    L = ["Planet close-up of star %d:" % k]
    L.append("  planet: %s" % ("class %d (%s)" % (env, ENV.get(env, "?")) if env else "no planet picture (no planet fit to settle)"))
    if mem.s(r + 0x64) != 0:
        # +0x64 is the colony's star gate (built through spending choice 6 once the
        # star gate technology is known, sm4; gives transports between two gated colonies of one
        # empire speed 35, sm3_f199e; ships 100, smov22_f1616; costs 100 a turn in upkeep, sm2_f08b7; from the game's code)
        # the star map also draws a gate mark at every gated star, whoever owns it (smov16_f02c9)
        L.append("  the panel's extra line: this colony has a star gate (between two gated colonies of one empire, ships travel at speed 100 and transports at 35)")
    if seen != -1:
        who = "your" if seen == 0 else "empire %d's" % seen
        er = mem.ds * 16 + EMP + seen * 0xdd4
        nd = max(0, min(mem.s(er + 0x3a0), 6))
        ships = [(d + 1, mem.w(er + 0x3ae + (k * 12 + d) * 2)) for d in range(nd)]
        ships = [(d, c) for d, c in ships if c]
        if ships:
            L.append("  %s ships in orbit, by design slot (pictures with counts): %s" % (who, ", ".join("design %d: %d" % sc for sc in ships)))
        L.append("  owner as last recorded: %s" % ("you" if seen == 0 else "empire %d" % seen))
        L.append("  planet size %d, waste %d (current values)" % (mem.s(r + 0x1e), mem.s(r + 0x34)))
        L.append("  factories %d, population %d, bases %d (as last recorded; also drawn as pictures)" % (
            mem.s(mem.farptr(0x7726) + 2 * k), mem.s(mem.farptr(0x772a) + 2 * k), mem.s(mem.farptr(0x7722) + 2 * k)))
        if seen == 0 or mem.s(r + 0x36) == 0:
            L.append("  growth: %+d (your colony only)" % (mem.s(r + 0x3c) - mem.s(r + 0x3a)))
    elif env:
        mineral = mem.s(r + 0x28)
        lab = (GROWTH.get(mem.s(r + 0x26)) if mineral == 2 else MINERAL.get(mineral, "mineral grade %d" % mineral))
        if lab:
            L.append("  feature: %s" % lab)
    return L

def screen_reloc(mem, F, g):
    """Ship relocation (smov15_f0000, code 9; runtime-checked). Own colonies are hot areas (DG 0x73de
    per star); choosing one previews it as the gathering point. Accept 271,163 (absent when the
    colony's build field +0x5a is 6); Cancel 227,163 or escape restores the old setting.
    The bottom-bar buttons also work here and keep the previewed choice; they are not offered."""
    acts = []
    for k in range(g["nstars"]):
        i = mem.dg(0x73de + 2 * k)
        if valid(F, i):
            acts.append(A("choose your colony at star %d as the gathering point" % k, "ANS %d" % i))
    f = at(F, 0, 271, 163)
    if f is not None: acts.append(A("accept the chosen gathering point", "ANS %d" % f))
    f = at(F, 0, 227, 163)
    if f is not None: acts.append(A("cancel (keep the old setting)", "ANS %d" % f))
    for f in by_kind(F, (11,)):
        acts.append(A("move the map view: point x y in the view (x 0..107, y 0..85)", "GRID %d {a} {b}" % f["i"], "cell"))
    return acts

def screen_transport(mem, F, g):
    """Troop transports (smov15_f07b6, code 10; from the game's code). Any star is a hot area; Accept 271,163,
    the amount slider at 258,124 with -/+ at 252,124 and 301,124 appear only when the chosen star
    is colonised, in range (+0x94 == 1), explored and of a class your technology can settle.
    Cancel 227,163 or escape restores the old order."""
    acts = []
    for k in range(g["nstars"]):
        i = mem.dg(0x73de + 2 * k)
        if valid(F, i):
            acts.append(A("choose star %d as the destination" % k, "ANS %d" % i))
    for f in by_kind(F, (6,)):
        acts.append(A("set how many troops to send (0..%d)" % f["hi"], "SLIDER %d {a}" % f["i"], "value"))
    f = at(F, 7, 252, 124) or at(F, 0, 252, 124)
    if f is not None: acts.append(A("one troop fewer", "ANS %d" % f))
    f = at(F, 7, 301, 124) or at(F, 0, 301, 124)
    if f is not None: acts.append(A("one troop more", "ANS %d" % f))
    f = at(F, 0, 271, 163)
    if f is not None: acts.append(A("accept: order the transports", "ANS %d" % f))
    f = at(F, 0, 227, 163)
    if f is not None: acts.append(A("cancel (keep the old order)", "ANS %d" % f))
    for f in by_kind(F, (11,)):
        acts.append(A("move the map view: point x y in the view (x 0..107, y 0..85)", "GRID %d {a} {b}" % f["i"], "cell"))
    return acts

def map_panel_acts(mem, F, g):
    """Actions shared by the star-map side panels (codes 13 and 21; smov12_f0000 / smov12_f22ac):
    the bottom bar (ship design withheld), other fleets, transports and orbits on the map,
    stars, the view grid; escape closes the panel."""
    acts = []
    for code, var, lab in ((1, 0x74c4, "open the game menu"), (3, 0x74c0, "open the fleet list"), (4, 0x74be, "open the galaxy overview map"),
                           (5, 0x74bc, "open the races screen (read-only)"), (6, 0x74ba, "open the planets list"), (7, 0x74b8, "open the research screen"),
                           (8, 0x74b6, "end the turn")):
        i = mem.dg(var)
        if valid(F, i): acts.append(A(lab, "ANS %d" % i))
    for k in range(g["nstars"]):
        i = mem.dg(0x73de + 2 * k)
        if valid(F, i): acts.append(A("select star %d (closes this panel)" % k, "ANS %d" % i))
    for k in range(max(0, g["nfleets"])):
        i = mem.dg(0xdb38 + 2 * k)
        if valid(F, i):
            o = mem.s(mem.farptr(FL) + k * FL_SZ)
            acts.append(A("look at fleet %d in flight (%s)" % (k, "yours" if o == 0 else "empire %d" % o), "ANS %d" % i))
    for k in range(max(0, min(g["ntrans"], 100))):
        i = mem.dg(0xda70 + 2 * k)
        if valid(F, i):
            o = mem.s(mem.farptr(TR) + k * TR_SZ)
            acts.append(A("look at transport %d (%s)" % (k, "yours" if o == 0 else "empire %d" % o), "ANS %d" % i))
    for j in range(0, max(1, min(g["nemp"], 6))):
        for s2 in range(g["nstars"]):
            i = mem.dg(0xd560 + 216 * j + 2 * s2)
            if valid(F, i):
                acts.append(A(("look at your ships in orbit at star %d" % s2) if j == 0 else ("look at empire %d's ships in orbit at star %d" % (j, s2)), "ANS %d" % i))
    acts.append(A("close the panel (escape)", "ESC"))
    return acts

def transport_panel_text(mem, g):
    k = mem.dg(0x74d8); r = mem.farptr(TR) + k * TR_SZ
    o = mem.s(r)
    L = ["Transport %d: %s, %d troops." % (k, "yours" if o == 0 else "empire %d's" % o, mem.s(r + 8))]
    if o == 0 or mem.dg(0x7b8c) != 0:
        d = mem.s(r + 6)
        L.append("Heading to star %d." % d)
        if o == 0 and 0 <= d < mem.dg(0xcb86):
            pl = mem.farptr(PL)
            e = travel_eta(mem, mem.dg(0x7c0c), mem.s(r + 2), mem.s(r + 4),
                           mem.s(pl + PL_SZ * d + 0xc), mem.s(pl + PL_SZ * d + 0xe))
            if e is not None:
                L.append("Arrival: in %d turn%s (the panel's ETA; checked against a screenshot)." % (e, "" if e == 1 else "s"))
        else:
            L.append("  The panel also gives the turns left; this text does not compute them for a rival transport.")
    else:
        L.append("The panel does not show where it is heading.")
    return L

def screen_council(mem, F, g):
    """High Council (smov18_f0000; from the game's code, runtime-checked in a game at turn 120). Pages that
    wait for any answer; then your vote (three hot areas at 150,169 / 150,179 / 150,189: first
    candidate, second candidate, abstain; the game reads the field number itself); then, if a
    candidate won, accept (160,169) or refuse (160,179) the result."""
    a, b = mem.dg(0xdd72), mem.dg(0xdd70)
    def who(e): return "you" if e == 0 else "empire %d" % e
    acts = []
    v1, v2, v3 = at(F, 7, 0x96, 0xa9), at(F, 7, 0x96, 0xb3), at(F, 7, 0x96, 0xbd)
    if v1 is not None and v2 is not None:
        acts.append(A("vote for %s" % who(a), "ANS %d" % v1))
        acts.append(A("vote for %s" % who(b), "ANS %d" % v2))
        if v3 is not None: acts.append(A("abstain", "ANS %d" % v3))
        return acts
    r1, r2 = at(F, 7, 0xa0, 0xa9), at(F, 7, 0xa0, 0xb3)
    if r1 is not None and r2 is not None:
        acts.append(A("accept the council's result (the game may end)", "ANS %d" % r1))
        acts.append(A("refuse the result (the game says this means war with the others)", "ANS %d" % r2))
        return acts
    f = at(F, 7, 0, 0)
    if f is not None: acts.append(A("continue", "ANS %d" % f))
    return acts

def council_text(mem, g):
    a, b = mem.dg(0xdd72), mem.dg(0xdd70)
    def who(e): return "you" if e == 0 else "empire %d" % e
    d = mem.ds * 16
    cur = mem.m[d + mem.dgu(0xdd74): d + mem.dgu(0xdd74) + 300].split(b"\0")[0]
    intro = mem.m[d + 0x570f: d + 0x570f + 300].split(b"\0")[0]
    if cur == intro:      # first page: the candidates are not named yet
        return (["High Council: the opening page is up (the candidates are named on the next page)."]
                + [GT_HEAD] + gt_lines([gt_clean(cur)]))
    L = ["High Council. Candidates: %s and %s." % (who(a), who(b))]
    if mem.dg(0xdd66) == 1:
        L.append("Tally on screen: %s %d, %s %d, of %d votes in the council (two thirds are needed)."
                 % (who(a), mem.dg(0xdd6e), who(b), mem.dg(0xdd6c), mem.dg(0xdd6a)))
    F = fields(mem)
    if at(F, 7, 0x96, 0xa9) is not None:
        L.append("Your turn to vote; the page gives your votes: %d." % mem.dg(0xdd9a))
    if at(F, 7, 0xa0, 0xa9) is not None:
        need = (mem.dg(0xdd6a) + 1) * 2 // 3
        won = [e for e, n in ((a, mem.dg(0xdd6e)), (b, mem.dg(0xdd6c))) if n >= need]
        L.append("Result on screen: %s reached two thirds (%d needed); the page asks whether you accept the ruling."
                 % (who(won[0]) if won else "a candidate", need))
    # smov18_f0000 sets the ending flag 0xcb7a to 1 or 2 before the
    # accept/refuse page and to 3 only after the last page. Accepting shows no further page, so a
    # council page with the flag at 1 or 2 and no accept/refuse field is the refusal page (from the game's code;
    # runtime-checked: after refusing, the races screen showed 'final war' with every empire and play went on).
    if mem.dg(0xcb7a) in (1, 2) and at(F, 7, 0xa0, 0xa9) is None:
        L.append("You refused the ruling: you are now at final war with every other empire, and play goes on "
                 "(the page says this in its own words, which are not passed on).")
    # the page's caption (who convenes, the nominees by leader and race, each empire's
    # vote, the outcome) is built in DG 0xde24 through the pointer DG 0xdd74 before each wait
    # (smov18_f0000, from the game's code; runtime-checked against screenshots)
    L.append("The screen shows portraits of the speakers and voters, with the caption below.")
    # who voted: while an empire's vote is shown, smov18_f0000 puts that voter's
    # portrait in the centre, DG 0xdd7a = DG 0xdd82[i] for voter DG 0xdda6[i] (from the game's code)
    sp = mem.dg(0xdd7a)
    if mem.dg(0xdd66) == 1 and sp != -1000:
        for i in range(max(0, min(mem.dg(0xddb2), 6))):
            if mem.dg(0xdd82 + 2 * i) == sp:
                v = mem.dg(0xdda6 + 2 * i)
                if 0 <= v < 6:
                    L.append("The centre portrait is the voter: %s." % ("you" if v == 0 else "empire %d" % v))
                break
    L += [GT_HEAD] + gt_lines([gt_clean(cur)])
    return L

def spies_rows(mem):
    ev = mem.farptr(0x778c)
    out = []
    for j in range(1, max(1, min(mem.dg(0xcb8a), 6))):
        if mem.dg(0x787a + 2 * j) != 0:
            out.append((j, mem.s(ev + 0x1f2 + 2 * j), mem.s(ev + 0x1fe + 2 * j)))
    return out

def screen_spies(mem, F, g):
    """Spies-caught page (smov17_f2b23, code 23, keyboard shortcut from the star map; runtime-checked).
    One full-screen hot area closes it."""
    f = at(F, 7, 0, 0)
    return [A("close the page", "ANS %d" % f)] if f is not None else []

TREATY = ["no treaty", "non-aggression pact", "alliance", "war", "final war"]
MISSION = {0: "hide", 1: "espionage (steal technology)", 2: "sabotage"}

def dgstr(mem, off, n=40):
    d = mem.ds * 16
    return mem.m[d + off: d + off + n].split(b"\0")[0].decode("latin-1")

def races_rows(mem):
    """Contacted empires in screen order (smov17_f0000: contact flag 0x787a and still in the game)."""
    ev = mem.farptr(0x778c)
    return [j for j in range(1, mem.dg(0xcb8a)) if mem.dg(0x787a + 2 * j) != 0 and mem.s(ev + 0xa0 + 2 * j) != -1]

def races_text(mem, g):
    """What the races screen draws, in our words (from the game's code, checked against a screenshot)."""
    rows = races_rows(mem)
    mode = mem.dg(0xd1e6)
    L = ["Races screen%s:" % {4: " (pick the race whose report you want)", 5: " (pick the race to meet)"}.get(mode, "")]
    if not rows:
        L.append("  No empire contacted yet.")
    prod = mem.w(mem.ds * 16 + 0x7b66) + 65536 * mem.w(mem.ds * 16 + 0x7b68)
    for k, j in enumerate(rows):
        sp = mem.dg(0x7b12 + 2 * j); n = mem.dg(0x7b44 + 2 * j)
        tr = mem.dg(0x7946 + 2 * j); trade = mem.dg(0x7952 + 2 * j)
        band = max(0, min(16, int(mem.dg(0x7886 + 2 * j) / 12) + 8))
        word = dgstr(mem, mem.dgu(0x3bda + 2 * band))
        # spy progress as the panel prints it
        L2 = sp * prod // 1000
        L1 = L2 + mem.dg(0x7b1e + 2 * j)
        m = mem.dg(0x7ba0) * 2 * n + 25
        if mem.dg(0x786e) == 9: m //= 2
        if m <= L1:
            c = 0
            while m <= L1:
                L1 -= m; m *= 2; c += 1
            pace = "%d new spies a turn" % c if c != 1 else "1 new spy a turn"
        elif L2 == 0:
            pace = "no new spies"
        else:
            kk = m - L1; h = kk // L2 + 1 + (1 if kk % L2 else 0)
            pace = "next spy in %d turns" % h
        line = ("  %d. empire %d: %s, %s, relations band '%s' (%d of 17 from worst), %s, spy spending %d.%d%% of planetary resources (%s), mission %s"
                % (k + 1, j, TREATY[tr] if 0 <= tr < 5 else "?", ("trade %d BC a turn" % trade) if trade else "no trade",
                   word, band + 1, ("%d spies" % n) if n != 1 else "1 spy", sp // 10, sp % 10, pace,
                   MISSION.get(mem.dg(0x7b36 + 2 * j), "?")))
        if mem.dg(0xd1f6 + 2 * k) != 0:
            line += "; the panel says their diplomat is gone"
        L.append(line)
    if rows:
        sec = mem.dg(0x7b42)
        tot = sum(mem.dg(0x7b12 + 2 * j) for j in rows) + sec
        L.append("  Security: +%d%% chance of catching enemy spies (slider %d of 200)." % (sec // 5 + (20 if mem.dg(0x786e) == 9 else 0), sec))
        L.append("  Allocations: %d.%d%% of planetary resources." % (tot // 10, tot % 10))
    # checked against a screenshot: after the contacted races the screen fills its five
    # panels with 'No Contact' for empires in the game not yet met, then empty frames
    ev = mem.farptr(0x778c)
    nc = [j for j in range(1, mem.dg(0xcb8a)) if j not in rows and mem.s(ev + 0xa0 + 2 * j) != -1]
    if nc:
        L.append("  %d more panel%s read 'No Contact' (an empire in the game you have not met)." % (len(nc), "" if len(nc) == 1 else "s"))
    L.append("  Each panel also shows the race's portrait and name (named below) and a marker along the relations bar (this text gives the band word).")
    return L

def screen_races(mem, F, g):
    """Races screen (smov17_f0000, star-map code 5; runtime-checked at turn 122).
    Buttons: status 165,180 (code 18), report 205,180 (then pick a race, code 19), audience 245,180
    only while no council ruling was refused (then pick a race, code 20 = diplomacy), OK 290,180.
    Per race k (column k//3, row k%3): mission radio hide/sabotage/espionage at 59/77/114, spy
    spending slider at 103,44 (0..100) with -/+ at 97,42 and 130,42; security slider 238,141 (0..200)
    with -/+ at 233,139 and 285,139. In pick mode each panel is a hot area and escape ends the pick."""
    acts = []; rows = races_rows(mem); mode = mem.dg(0xd1e6)
    if mode in (4, 5):
        for k, j in enumerate(rows):
            x = k // 3 * 157; y = k % 3 * 64
            f = at(F, 7, x + 4, y + 5)
            if f is not None:
                if mode == 5 and mem.s(mem.ds * 16 + 0xd1f6 + 2 * k) != 0:
                    # smov17_f0000 ignores a pick whose diplomat is gone (runtime-checked: back to the screen)
                    acts.append(A("empire %d's diplomat is gone: picking it only ends the pick, no audience" % j, "ANS %d" % f))
                else:
                    acts.append(A(("show the report on empire %d" if mode == 4 else "ask empire %d for an audience (diplomacy)") % j, "ANS %d" % f))
        acts.append(A("stop picking (escape)", "ESC"))
        return acts
    for (x, y, lab) in ((165, 180, "open the status page (empire comparison)"), (205, 180, "open a race report (pick the race next)"),
                        (245, 180, "ask for an audience (diplomacy; pick the race next)"), (290, 180, "close the races screen (OK)")):
        f = at(F, 0, x, y)
        if f is not None: acts.append(A(lab, "ANS %d" % f))
    for k, j in enumerate(rows):
        x = k // 3 * 157; y = k % 3 * 64
        cur = mem.dg(0xd1c2 + 2 * k)
        for dx, v in ((59, 0), (114, 1), (77, 2)):
            f = at(F, 3, x + dx, y + 55)
            if f is not None and cur != v:
                acts.append(A("set the spy mission against empire %d to %s" % (j, MISSION[v]), "ANS %d" % f))
        f = at(F, 6, x + 103, y + 44)
        if f is not None: acts.append(A("set spy spending against empire %d (0..100, tenths of a percent of resources; the -/+ step is 4)" % j, "SLIDER %d {a}" % f, "value"))
        for dx, lab in ((97, "lower"), (130, "raise")):
            f = at(F, 7, x + dx, y + 42)
            if f is not None: acts.append(A("%s spy spending against empire %d a step" % (lab, j), "ANS %d" % f))
    f = at(F, 6, 238, 141)
    if f is not None: acts.append(A("set security spending (0..200, tenths of a percent of resources; the -/+ step is 10)", "SLIDER %d {a}" % f, "value"))
    for x0, lab in ((233, "lower"), (285, "raise")):
        f = at(F, 7, x0, 139)
        if f is not None: acts.append(A("%s security spending a step" % lab, "ANS %d" % f))
    return acts

def _steps(v, step):
    prev = 0; i = 0
    while v > step:
        v -= step; i += 1; prev = step; step <<= 1
    return i * 10 + (v * 10 // (step - prev))

def status_bars(mem, g):
    """Bar lengths (0..100) that the status page draws, per empire on the page."""
    d = mem.ds * 16
    rows = [0] + [j for j in range(1, mem.dg(0xcb8a)) if mem.dg(0x787a + 2 * j) != 0]
    pl = mem.farptr(PL); n = g["nstars"]
    dz = mem.farptr(0xcb66)
    val = {}
    for e in rows:
        er = d + EMP + e * 0xdd4
        tot = 0
        for j in range(max(0, min(mem.s(er + 0x3a0), 6))):
            kind = mem.s(dz + e * 0x468 + j * 0x44 + 0x18)
            tot += mem.w(dz + e * 0x468 + 0x45c + 2 * j) * [1, 5, 25, 125, 0][max(0, min(kind, 4))]
        fleet = min(_steps(min(tot, 3250000), 125), 100)
        tech = sum(mem.s(d + 0x7ba0 + e * 0xdd4 + 2 * k) for k in range(6)) // 3
        prod = mem.w(d + 0x7b66 + e * 0xdd4) + 65536 * mem.w(d + 0x7b68 + e * 0xdd4)
        prodv = _steps(prod, 100)
        popsum = sum(mem.s(pl + k * PL_SZ + 0x3a) for k in range(n) if mem.s(pl + k * PL_SZ + 0x36) == e)
        popv = popsum // (n * 3 // 2 + 1)
        plv = 100 * sum(1 for k in range(n) if mem.s(pl + k * PL_SZ + 0x36) == e) // (n + 1)
        val[e] = [max(0, min(100, v)) for v in (fleet, tech, prodv, popv, plv)]
    best = max([sum(v) for v in val.values()] + [0])
    for e in rows:
        val[e].append(100 if best == 0 else sum(val[e]) * 100 // best)
    return rows, val

def status_text(mem, g):
    rows, val = status_bars(mem, g)
    names = ["fleet strength", "technology", "production", "population", "planets", "total power"]
    L = ["Status page (empire comparison): bar lengths out of 100, rounded to the nearest 5 as the eye reads them."]
    def r5(v):
        # a short bar that rounds to 0 is still drawn on the page, so say so
        return "under 5" if 0 < v and 5 * ((v + 2) // 5) == 0 else str(5 * ((v + 2) // 5))
    if isinstance(g.get("turn"), int):
        L.append("  The page shows the year: %d." % (2299 + g["turn"]))
    for k, nm in enumerate(names):
        L.append("  %s: %s" % (nm, ", ".join("%s %s" % ("you" if e == 0 else "empire %d" % e, r5(val[e][k])) for e in rows)))
    L.append("  The page names each race; the names follow below. The bars carry no numbers on screen.")
    return L

def screen_status(mem, F, g):
    """Status page (smov17_f1597, races-screen code 18; runtime-checked): one full-screen hot area closes it."""
    f = at(F, 7, 0, 0)
    return [A("close the status page", "ANS %d" % f)] if f is not None else []

TECHFIELD = ["computers", "construction", "force fields", "planetology", "propulsion", "weapons"]

def report_text(mem, g):
    """What the race report draws for the empire at DG 0xd1ce (from the game's code, checked against a screenshot)."""
    d = mem.ds * 16; e = mem.dg(0xd1ce); ev = mem.farptr(0x778c); dz = mem.farptr(0xcb66)
    def er(off, k=0): return mem.s(d + off + e * 0xdd4 + 2 * k)
    yrs = mem.dg(0xcc84) - er(0x863c) - 1
    L = ["Race report on empire %d. The page gives its leader's personality and aim as: '%s', '%s'."
         % (e, dgstr(mem, mem.dgu(0x0250 + 2 * er(0x7872))), dgstr(mem, mem.dgu(0x0270 + 2 * er(0x7874))))]
    L.append("  Report age: %s." % ("current" if yrs < 2 else "%d years old" % yrs))
    allies = [k for k in range(mem.dg(0xcb8a)) if k != e and er(0x7946, k) == 2 and mem.s(ev + 0xa0 + 2 * k) != -1][:3]
    wars = [k for k in range(mem.dg(0xcb8a)) if k != e and er(0x7946, k) >= 3 and mem.s(ev + 0xa0 + 2 * k) != -1][:3]
    nm = lambda k: "you" if k == 0 else "empire %d" % k
    L.append("  Alliances: %s. Wars: %s." % (", ".join(map(nm, allies)) or "none", ", ".join(map(nm, wars)) or "none"))
    for r in range(6):
        cnt = er(0x7bf4, r); lim = er(0x8630, r)
        lst = [mem.b(dz + e * 0x468 + 0x2dc + r * 60 + i) for i in range(max(0, min(cnt, 60)))]
        n = 0
        for i, t in enumerate(lst):
            if t <= lim: n = i + 1
        start = max(0, n - 8); shown = lst[start:n]
        mine = set(mem.b(dz + 0x2dc + r * 60 + i) for i in range(max(0, min(mem.s(d + 0x7bf4 + 2 * r), 60))))
        L.append("  %s: %s" % (TECHFIELD[r], ", ".join("level %d%s" % (t, "" if t in mine else " (you lack it)") for t in shown) or "none shown"))
    L.append("  The page shows a portrait; it lists at most 3 allies, 3 wars and the last 8 technologies per field,"
             " as given here. Technology and race names follow below.")
    if not GT_OFF:
        texts = []
        for r in range(6):
            cnt = er(0x7bf4, r); lim = er(0x8630, r)
            lst = [mem.b(dz + e * 0x468 + 0x2dc + r * 60 + i) for i in range(max(0, min(cnt, 60)))]
            n = 0
            for i, t in enumerate(lst):
                if t <= lim: n = i + 1
            shown = lst[max(0, n - 8):n]
            texts.append("%s: %s" % (TECHFIELD[r], "; ".join("level %d %s" % (t, research_item_name(mem, r, t)) for t in shown) or "none shown"))
        L += [GT_HEAD] + gt_lines(texts)
    return L

def screen_report(mem, F, g):
    """Race report (smov17_f1d63, races-screen code 19; runtime-checked): one full-screen hot area closes it."""
    f = at(F, 7, 0, 0)
    return [A("close the race report", "ANS %d" % f)] if f is not None else []

def diplo_text(mem, g):
    """Diplomat message (smov10_f45eb; text built by the game into DG 0xe20c; runtime-checked)."""
    raw = dgstr(mem, 0xe20c, 400)
    txt = "".join(c if 32 <= ord(c) < 127 else " " for c in raw).strip()
    return ["Message from empire %d's ambassador (message type %d): \"%s\"" % (mem.dg(0xd4aa), mem.dg(0xd4a4), " ".join(txt.split())),
            "  The screen also shows the ambassador's portrait (not described here); the race is named in the names block below."]

def screen_diplo(mem, F, g):
    f = at(F, 7, 0, 0)
    return [A("continue (close the message)", "ANS %d" % f)] if f is not None else []

def ground_text(mem, g):
    """Ground combat (smov19_f0a59; runtime-checked against screenshots). Left side: the empire at DG 0xcd0c
    with the troops at DG 0xcd14 and its equipment lines at 0xccf2; right side: the empire at DG 0xcd0e (or
    rebels) with the troops at DG 0xcd16 and lines at 0xccf8. The fight plays out on its own; a key skips
    ahead. Race, tech and star names go only on game-text lines."""
    d = mem.ds * 16
    R = lambda o: "".join(chr(c) if 32 <= c < 127 else " " for c in gt_cstr(mem, d + o, 40))
    def who(e): return "your" if e == 0 else "empire %d's" % e
    L_, R_ = mem.dg(0xcd0c), mem.dg(0xcd0e)
    lt, rt = mem.dg(0xcd14), mem.dg(0xcd16)
    rebels = mem.dg(0xccee) == 1
    rname = "the rebels'" if rebels else who(R_)
    star = mem.dg(0xcd36); attacker_left = mem.dg(0xcd04) != 0
    L = ["Ground combat at star %d: %s troops %d (left) against %s troops %d (right)." % (star, who(L_), lt, rname, rt)]
    T = []
    if mem.dg(0xcd2a) < 50:
        if not rebels:
            L.append("  Opening banner: %d of %d transports got through the defences and land."
                     % (mem.dg(0xcd1e), mem.dg(0xcd1c)))
            T.append(str(mem.dg(0xcd1e)) + R(0x59b8) + str(mem.dg(0xcd1c)) + R(0x596a)
                     + race_name(mem, L_ if attacker_left else R_) + R(0x59c1))
            T.append(R(0x59f4) + race_name(mem, R_ if attacker_left else L_) + R(0x59ff))
        else:
            L.append("  Opening banner: %d transports land to take the colony back from the rebels." % mem.dg(0xcd1e))
            T.append(str(mem.dg(0xcd1e)) + R(0x59cd))
        L.append("  The fight plays out by itself after the banner.")
    else:
        sname = star_name(mem, star)
        T.append("%d %s%s | %d %s%s" % (lt, race_name(mem, L_), R(0x5a09), rt, R(0x5a11).strip() if rebels else race_name(mem, R_), R(0x5a09)))
        T.append("Left equipment: " + "; ".join(dgstr(mem, mem.dgu(0xccf2 + 2 * i), 40) for i in range(max(0, min(mem.dg(0xcd00), 3)))))
        T.append("Right equipment: " + "; ".join(dgstr(mem, mem.dgu(0xccf8 + 2 * i), 40) for i in range(max(0, min(mem.dg(0xcd02), 3)))))
        if lt and rt:
            L.append("  The fight is under way; the counts above fall as it goes.")
            T.insert(0, R(0x5a18) + sname)
        elif mem.dg(0xddb4) == 1:
            n = lt if attacker_left else rt
            if n:
                L.append("  The fight is over: the attackers won and take the colony.")
                T.insert(0, (R(0x5a35) if (attacker_left and rebels) else race_name(mem, R_ if not attacker_left else L_) + R(0x5a2a)) + sname)
                if not rebels:
                    if mem.dg(0xcd08) > 0:
                        L.append("  Factories captured: %d." % mem.dg(0xcd08))
                        T.append(str(mem.dg(0xcd08)) + R(0x5a6d))
                    nt = mem.dg(0xcd06)
                    if nt > 0:
                        mine = (R_ != 0) if not attacker_left else (R_ == 0)
                        if mine:
                            L.append("  The page lists %d technolog%s the attackers took (named below)." % (nt, "y" if nt == 1 else "ies"))
                            T.append(R(0x5a81) + ": " + "; ".join(research_item_name(mem, mem.dg(0xd33e + 2 * i), mem.dg(0xd332 + 2 * i)) for i in range(min(nt, 6))))
                        else:
                            L.append("  The page says new technology was found (it is announced on its own page).")
                            T.append(R(0x5a93))
            else:
                L.append("  The fight is over: the defenders held the colony.")
                T.insert(0, ((R(0x5a50) if rebels and attacker_left else race_name(mem, L_ if not attacker_left else R_)) + R(0x5a56)) + sname)
    return L + [GT_HEAD] + gt_lines([re.sub(" +", " ", t).strip() for t in T if t.strip()])

def screen_ground(mem, F, g):
    f = at(F, 7, 0, 0)
    return [A("continue (skip ahead)", "ANS %d" % f)] if f is not None else []

def list_menu(mem, F):
    """A list menu (shared by many screens; each entry has its text at DG +0x16 and its item
    number at +0x18). Offered items become actions labelled with the text the menu shows; items the
    menu shows dimmed are listed as not offered. Used by the audience's proposal menus (runtime-checked)."""
    acts = []
    for f in sorted((f for f in F.values() if f["kind"] == 10 and f["en"]), key=lambda f: f["i"]):
        txt = dgstr(mem, f["lo"] & 0xffff, 60).lstrip("[ ").strip()
        if txt:
            acts.append(A("pick '%s'" % txt, "ANS %d" % f["i"]))
    return acts

def list_menu_text(mem):
    """Menu heading (DG 0xde24, the audience copies it there) and the items the menu shows dimmed."""
    F = fields(mem)
    items = [f for f in F.values() if f["kind"] == 10]
    if not items:
        return []
    out = ["Menu heading on screen: '%s'" % " ".join(dgstr(mem, 0xde24, 400).split())]
    dim = [dgstr(mem, f["lo"] & 0xffff, 60).lstrip("[ ").strip() for f in sorted(items, key=lambda f: f["i"]) if not f["en"]]
    dim = [d for d in dim if d]
    if dim:
        out.append("Shown dimmed (not offered now): " + "; ".join("'%s'" % d for d in dim))
    # some audience menus list races by name (the pick-a-race menus); elsewhere this
    # text uses empire numbers, so map only the names this menu shows
    shown = [dgstr(mem, f["lo"] & 0xffff, 60).lstrip("[ ").strip() for f in sorted(items, key=lambda f: f["i"])]
    pairs = []
    for e in range(1, max(1, min(mem.dg(0xcb8a), 6))):
        nm = (dgstr(mem, mem.dgu(0x014e + 2 * mem.s(mem.ds * 16 + EMP + e * 0xdd4)), 24).split() or [""])[0]
        if nm and any(x.startswith(nm) for x in shown):
            pairs.append("'%s' is empire %d" % (next(x for x in shown if x.startswith(nm)), e))
    if pairs:
        out.append("Races named in this menu: " + "; ".join(pairs) + ".")
    return out

def screen_audience(mem, F, g):
    """Audience screen main loop (smov10_f0000, races-screen code 20, or a rival's proposal; runtime-checked).
    Mode DG 0xd4ac: 0 greeting (a click opens your own proposals), 1 closing, 2 the rival's proposal
    (a click opens accept/refuse), 6 a message only. One full-screen hot area; escape leaves."""
    L = list_menu(mem, F)
    if L:
        return L
    f = at(F, 7, 0, 0)
    mode = mem.dg(0xd4ac)
    lab = {0: "continue to your proposals", 2: "continue to your answer (accept or refuse)"}.get(mode, "continue (close)")
    acts = [A(lab, "ANS %d" % f)] if f is not None else []
    return acts


# ---------------------------------------------------------------- ship design (smov2_f0000)
DESIGN_PARTS = [  # (picker field var, picker number, our name)
    (0xcf30, 1, "computer"), (0xcf36, 2, "shield"), (0xcf34, 3, "ECM"),
    (0xcf32, 4, "armour"), (0xcf38, 5, "engine"), (0xcf5e, 6, "manoeuvre")]
HULLS = ["small", "medium", "large", "huge"]

def nstr(mem, ptr, n=60):
    return dgstr(mem, ptr & 0xffff, n)

def design_text(mem, g):
    """What the design screen draws (from the game's code; checked against a
    screenshot). Part names, notes and the design name are the player's own design data as the screen
    shows it; they are printed here but never written to the session log."""
    d = lambda o: mem.dg(o)
    hull = d(0xcf78)
    sp = [d(0xcf92), d(0xcf94), d(0xcf96)]
    bm = max(mem.b(mem.ds * 16 + 0x2087 + 50 * k) for k in sp)   # the game uses the largest of three
    ba = sum(mem.b(mem.ds * 16 + 0x208f + 50 * k) for k in sp)
    man = d(0xcfa0)
    L = ["Ship design (your empire's design slots used: %d of 6)." % d(0xcf1e)]
    L.append("Name: %s" % dgstr(mem, 0xcf60, 15))
    sizes = []
    for i in range(4):
        tag = HULLS[i] + (" (chosen)" if i == hull else "") + (" (the design does not fit; shown dimmed)" if d(0x2684 + 18 * i) else "")
        sizes.append(tag)
    L.append("Ship size: " + ", ".join(sizes))
    base, cnt = d(0x267e + 18 * hull) + d(0xcf5a), d(0x267c + 18 * hull)
    L.append("Ship picture: %d of %d for this size" % (d(0xcf7a) - base + 1, cnt))
    tot = d(0x2678 + 18 * hull)
    tot = tot + (tot * d(0xcf22)) // 100 + (tot * 2 * d(0xcf16)) // 100
    L.append("Ship cost %d BC; total space %d; available space %d" % (d(0xcf74), tot, d(0xcf76)))
    dim = lambda v: " (label shown dimmed)" if d(v) else ""
    comp, shld, ecm, arm, eng = d(0xcf9c), d(0xcf98), d(0xcf9a), d(0xcf9e), d(0xcf8c)
    L.append("Computer: %s%s; attack level %d" % (nstr(mem, d(0x1a70 + 30 * comp)) if comp > 0 else "none", dim(0xce60),
             d(0x1a8c + 30 * comp) + ba))
    sh = "none"
    if shld > 0:
        a = d(0x1d92 + 30 * shld)
        sh = "%s (absorbs %d hit%s)" % (nstr(mem, d(0x1d78 + 30 * shld)), a, "" if a == 1 else "s")
    L.append("Shield: %s%s" % (sh, dim(0xce5c)))
    L.append("ECM: %s%s; missile defence %d" % (nstr(mem, d(0x1f1c + 30 * ecm)) if ecm > 0 else "none", dim(0xce5e),
             d(0x1f38 + 30 * ecm) + d(0x2682 + 18 * hull) + bm + man + 1))
    L.append("Armour: %s%s; hit points %d" % (nstr(mem, d(0x1c44 + 22 * arm)), dim(0xce52), d(0xcfa2)))
    L.append("Engine: %s%s; warp %d" % (nstr(mem, d(0x1bd8 + 12 * eng)), dim(0xce50), d(0x1be0 + 12 * eng)))
    L.append("Manoeuvre class %d%s; defence %d; combat speed %d" % (man + bm + 1, dim(0xce4e),
             man + d(0x2682 + 18 * hull) + bm + 1, (man + 3) // 2 + bm // 2))
    for i in range(4):
        w = d(0xcf7c + 2 * i)
        if w:
            lo, hi = d(0x0e74 + 48 * w), d(0x0e76 + 48 * w)
            L.append("Weapon %d: %d x %s, damage %s, range %d, notes: %s%s" % (
                i + 1, d(0xcf84 + 2 * i), nstr(mem, d(0x0e70 + 48 * w)), str(lo) if lo == hi else "%d-%d" % (lo, hi),
                d(0x0e78 + 48 * w), nstr(mem, d(0x0e72 + 48 * w)).strip() or "-", dim(0xce54 + 2 * i)))
        else:
            L.append("Weapon %d: none%s" % (i + 1, dim(0xce54 + 2 * i)))
    for i in range(3):
        k = d(0xcf92 + 2 * i)
        L.append("Special %d: %s%s" % (i + 1, "%s (%s)" % (nstr(mem, d(0x2066 + 50 * k)), nstr(mem, d(0x2068 + 50 * k), 80)) if k else "none",
                                       dim(0xce48 + 2 * i)))
    return L

def screen_design(mem, F, g):
    """Ship design screen main loop (smov2_f0000, star-map code 2). Field numbers come from the
    screen's own field variables (runtime-mapped)."""
    acts = []
    d = lambda o: mem.dg(o)
    for i in range(4):
        f = d((0xcf4a, 0xcf48, 0xcf46, 0xcf44)[i])
        if valid(F, f) and d(0x2684 + 18 * i) == 0 and i != d(0xcf78):
            acts.append(A("set the ship size to %s" % HULLS[i], "ANS %d" % f))
    for var, lab in ((0xcf3e, "next ship picture"), (0xcf3c, "previous ship picture")):
        if valid(F, d(var)):
            acts.append(A(lab, "ANS %d" % d(var)))
    for var, n, lab in DESIGN_PARTS:
        if valid(F, d(var)):
            acts.append(A("choose the %s (opens a list)" % lab, "ANS %d" % d(var)))
    for i in range(4):
        for var, lab in ((0x26bc, "choose weapon %d (opens a list)"), (0x26be, "add one to weapon %d's count"),
                         (0x26c0, "take one from weapon %d's count")):
            f = d(var + 10 * i)
            if valid(F, f) and (var == 0x26bc or d(0xcf7c + 2 * i)):
                acts.append(A(lab % (i + 1), "ANS %d" % f))
    for i in range(3):
        f = d(0xcf2a + 2 * i)
        if valid(F, f):
            acts.append(A("choose special %d (opens a list)" % (i + 1), "ANS %d" % f))
    f = d(0xcf24)
    if valid(F, f):
        ff = F[f]
        acts.append(A("type a name for the design (up to 11 letters, digits, spaces, dashes or dots)",
                      "FIELDTEXT %d %d {t}" % ((ff["x0"] + ff["x1"]) // 2, (ff["y0"] + ff["y1"]) // 2), "text"))
    for var, lab in ((0xcf0c, "clear the design (back to a bare hull)"), (0xcf1c, "build: accept this design"),
                     (0xcf1a, "cancel (leave without a new design)")):
        if valid(F, d(var)):
            acts.append(A(lab, "ANS %d" % d(var)))
    return acts

def picker_rows(mem, F):
    head = re.sub(r"\x1d.", " | ", dgstr(mem, 0xde24, 80)).strip()
    rows = []
    for f in sorted((f for f in F.values() if f["kind"] == 10), key=lambda f: f["i"]):
        raw = mem.m[mem.ds * 16 + (f["lo"] & 0xffff): mem.ds * 16 + (f["lo"] & 0xffff) + 80].split(b"\0")[0]
        txt = re.sub(rb"\x1d.", b" | ", raw).decode("latin-1").strip()
        if txt != head:   # the list menu also registers its heading line as a disabled row
            rows.append((f, txt))
    return rows

def picker_text(mem, g):
    F = fields(mem)
    rows = picker_rows(mem, F)
    head = re.sub(r"\x1d.", " | ", dgstr(mem, 0xde24, 80)).strip()
    L = ["List of parts for the design (heading on screen: %s)" % head]
    for k, (f, t) in enumerate(rows, 1):
        L.append("  row %d: %s%s" % (k, t, "" if f["en"] else "  [shown dimmed: does not fit or not offered]"))
    return L

def screen_picker(mem, F, g):
    """Design part list (pickers, all through the shared list menu; runtime-checked).
    Escape keeps the part as it was."""
    acts = []
    for k, (f, t) in enumerate(picker_rows(mem, F), 1):
        if f["en"]:
            acts.append(A("pick row %d" % k, "ANS %d" % f["i"]))
    return acts

def at_any(F, x0, y0):
    for f in F.values():
        if f["x0"] == x0 and f["y0"] == y0:
            return f["i"]
    return None

def own_designs(mem):
    """Your empire's design records (far ptr DG 0xcb66, 0x44 bytes each; ships in service at +0x45c).
    Own data only: the same block the design picker draws from."""
    t = mem.farptr(0xcb66); out = []
    for i in range(max(0, min(mem.dg(0x7c0e), 6))):
        r = t + 0x44 * i
        w = lambda o: mem.w(r + o)
        out.append(dict(name=mem.m[r:r + 20].split(b"\0")[0].decode("ascii", "replace"), cost=w(0x14), hull=w(0x18),
                        weap=[(w(0x1c + 2 * k), w(0x24 + 2 * k)) for k in range(4)], eng=w(0x2c),
                        spec=[w(0x32), w(0x34), w(0x36)], shld=w(0x38), ecm=w(0x3a), comp=w(0x3c), arm=w(0x3e),
                        man=w(0x40), hits=w(0x42), ships=mem.w(t + 0x45c + 2 * i)))
    return out

def rival_design_names(mem, e, slots):
    """Design names the rival-ships panel prints under each picture (smov12_f2842: far ptr DG 0xcb66,
    0x468 bytes per empire, 0x44 per design, name at +0). Only designs with ships shown; game text."""
    if not slots:
        return []
    t = mem.farptr(0xcb66) + 0x468 * e
    names = ["design %d = %s" % (d, gt_clean(mem.m[t + 0x44 * (d - 1):t + 0x44 * (d - 1) + 20].split(b"\0")[0]))
             for d in slots]
    return ["Design names under the pictures:"] + gt_lines(["; ".join(names) + "."])

def own_designs_text(mem, head):
    """One line per own design, with the figures the design list draws; the derived
    figures use the game's own formulas (from the game's code) and matched a screenshot.
    Gap: the shots-per-battle mark beside missile weapons is not read."""
    d = lambda o: mem.dg(o)
    sb = lambda k, o: mem.b(mem.ds * 16 + 0x2086 + o + 50 * k)
    L = [head]
    for i, x in enumerate(own_designs(mem), 1):
        ws = ", ".join("%d x %s" % (n, nstr(mem, d(0x0e70 + 48 * k))) for k, n in x["weap"] if k and n) or "no weapons"
        sp = ", ".join(nstr(mem, d(0x2066 + 50 * k)) for k in x["spec"] if k) or "no specials"
        bm = max(sb(k, 1) for k in x["spec"])
        hd = d(0x2682 + 18 * x["hull"]) if 0 <= x["hull"] < 4 else 0
        beam = x["man"] + hd + bm + 1
        att = d(0x1a8c + 30 * x["comp"]) + (1 if max(sb(k, 9) for k in x["spec"]) else 0)
        L.append("  design %d: %s, %s size, cost %d BC, %d in service; beam defence %d, missile defence %d, "
                 "attack level %d, hit points %d, shield %d, warp %d, combat speed %d; %s; %s" % (
            i, x["name"], HULLS[x["hull"]] if 0 <= x["hull"] < 4 else "?", x["cost"], x["ships"], beam,
            d(0x1f38 + 30 * x["ecm"]) + beam, att, x["hits"], d(0x1d92 + 30 * x["shld"]),
            d(0x1be0 + 12 * x["eng"]), (x["man"] + 3) // 2 + bm // 2, ws, sp))
    return L

def screen_scrappick(mem, F, g):
    """Scrap picker (smov12_f179e, code 15; from the game's code, runtime-checked). One button per design at
    106, 32*i+6, only when you have more than one design; the whole screen is an exit area.
    Reached from the fleet list's design-list button (leaving goes back to the fleet list; after a scrap
    the list shows again), or after accepting a seventh design (runtime: leaving, or answering no, drops
    the new design and returns to the star map; yes scraps the chosen slot and stores the new design)."""
    acts = []
    if mem.dg(0x7c0e) > 1:
        for i in range(min(mem.dg(0x7c0e), 6)):
            f = at_any(F, 106, (i << 5) + 6)
            if f is not None:
                acts.append(A("pick design %d to scrap (asks you to confirm)" % (i + 1), "ANS %d" % f))
    f = at_any(F, 0, 0)
    if f is not None:
        acts.append(A("leave without scrapping", "ANS %d" % f))
    return acts

def screen_scrapconfirm(mem, F, g):
    """Scrap confirmation (smov12_f1d1b, code 16; from the game's code, runtime-checked). Left button at 116,132
    keeps the design; right button at 165,132 scraps it (ships of that design are removed
    and a quarter of their cost comes back)."""
    acts = []; n = mem.dg(0xd4cc) + 1
    f = at_any(F, 116, 132)
    if f is not None: acts.append(A("no, keep design %d" % n, "ANS %d" % f))
    f = at_any(F, 165, 132)
    if f is not None: acts.append(A("yes, scrap design %d and any ships of it" % n, "ANS %d" % f))
    return acts

def screen_sixfull(mem, F, g):
    """Notice that all six design slots are full (smov12_f2b15; from the game's code, runtime-checked). Any click
    goes on to the scrap picker."""
    f = at_any(F, 0, 0)
    return [A("continue to the scrap list", "ANS %d" % f)] if f is not None else []

def screen_bombask(mem, F, g):
    """Your ships orbit an enemy colony: bomb it? (sm5_f0332; reached after
    the bombing check; from the game's code). Left button 227,164 (or Escape/right click) leaves it alone;
    right button 271,164 bombs. The result then shows on the bombardment page."""
    acts = []
    for x, lab in ((0xe3, "no: leave the colony alone"), (0x10f, "yes: bomb the colony")):
        i = at_any(F, x, 0xa4)
        if i is not None:
            acts.append(A(lab, "ANS %d" % i))
    return acts

def screen_steal(mem, F, g):
    """Spies succeeded: choose what to steal (smov13_f1436; from the game's code).
    One hot area per research field that holds a technology the spies can take, laid out in two
    columns of three (x 18/120, y 95/117/139). Each box shows only the field's name; the game then
    gives you that field's technology. Escape leaves the page and takes nothing (from the game's code)."""
    acts = []
    for r in range(6):
        i = at(F, 7, (r // 3) * 102 + 18, (r % 3) * 22 + 95)
        if i is not None and mem.dg(0xd520 + 2 * r) != 0:
            acts.append(A("steal from %s (the box names only the field)" % TECHFIELD[r], "ANS %d" % i))
    return acts

def race_name(mem, e):
    """Race name of empire E as the game prints it (table DG 0x14e by the race word of the empire record,
    DG 0x786e + 0xdd4*e; from the game's code, runtime-checked). Game text: show only through gt_lines."""
    d = mem.ds * 16
    if not 0 <= e < 6:
        return ""
    r = mem.dg(0x786e + 0xdd4 * e)
    if not 0 <= r < 10:
        return ""
    return gt_clean(gt_cstr(mem, d + mem.w(d + 0x14e + 2 * r), 30))

def race_names_line(mem, es, what="Race names of the empires named above by number"):
    """One game-text line naming each empire number in ES by race, or [] when game text is off."""
    es = [e for e in dict.fromkeys(es) if isinstance(e, int) and 0 <= e < 6]
    if not es or GT_OFF:
        return []
    return [GT_HEAD] + gt_lines(["%s: %s." % (what, "; ".join("empire %d = %s" % (e, race_name(mem, e) or "?") for e in es))])

def star_name(mem, n):
    """Star name as the game prints it (planet record +0, up to 15 bytes; from the game's code, runtime-checked
    against the planet panel). Game text: show only through gt_lines."""
    if not 0 <= n < 108:
        return ""
    return gt_clean(gt_cstr(mem, mem.farptr(PL) + PL_SZ * n, 15))

def exploration_text(mem, st):
    """the exploration report's own words (sm4_f042d, drawn by sm4_f057c and sm4_f07a1;
    , from the game's code, compared with a screenshot). The panel draws the star's planet
    panel (name, type word, POP .. MAX), then "how it was explored" or the colony question, then the
    environment and mineral notes with their effect lines. Our summary first; the words as game text."""
    if not 0 <= st < mem.dg(0xcb86):
        return []
    d = mem.ds * 16
    S = lambda o: gt_clean(gt_cstr(mem, d + o, 40))
    r = mem.farptr(PL) + PL_SZ * st
    env, grow, mine = mem.s(r + 0x20), mem.s(r + 0x26), mem.s(r + 0x28)
    L, T = [], [planet_panel_gt(mem, st)]
    if mem.dg(0xccb8) == 0:
        if mem.dg(0xccb2) == 1:
            L.append("The report says your planetary scanners explored the star.")
            T.append(" ".join(S(o) for o in (0x569, 0x573, 0x57c, 0x58a)))
        else:
            L.append("The report says your scout ships explored the star.")
            T.append(" ".join(S(o) for o in (0x596, 0x57c, 0x58a)))
    else:
        L.append("The report asks whether to build a new colony here (the No and Yes buttons are the actions).")
        T.append(S(0x5a2) + " " + S(0x5aa))
    if env == 0:
        L.append("The star has no planet that can be settled (the report still names it and says how it was explored).")
    if env != 0:
        eff = []
        if grow != 1 and grow in (0, 2, 3):
            top, bot = {0: (0x5dc, 0x5d0), 2: (0x5ec, 0x5e4), 3: (0x5fd, 0x5f8)}[grow]
            T.append(S(top) + " " + S(bot) + ": " + S(0x608) + " " + S({0: 0x61a, 2: 0x625, 3: 0x635}[grow]))
            eff.append("population growth %s" % {0: "is halved", 2: "is +50%", 3: "is doubled"}[grow])
        if mine != 2 and mine in (0, 1, 3, 4, 5, 6):
            T.append(S({0: 0x641, 1: 0x64c, 3: 0x659, 6: 0x659, 4: 0x663, 5: 0x670}[mine]) + ": " + (
                S(0x6b8) + " " + S(0x6ca) + " " + S(0x6d8 if mine == 3 else 0x6e5) if mine in (3, 6) else
                S(0x67b) + " " + S(0x68b) + " " + S({0: 0x69d, 1: 0x61d, 4: 0x638, 5: 0x6af}[mine])))
            eff.append({0: "industry yields a third", 1: "industry yields half", 3: "research doubled",
                        6: "research quadrupled", 4: "industry doubled", 5: "industry tripled"}[mine])
        if eff:
            L.append("Effects the report states: %s." % "; ".join(eff))
    return L + [GT_HEAD] + gt_lines(T)

def planet_panel_gt(mem, n):
    """The small planet panel's words (smov13_f197b and the star map's panel): star name, then
    UNEXPLORED, or the planet-type word (table DG 0x4cb8) and its POP .. MAX figure (size +0x1e less
    +0x34, at least 10), or the rebellion/unrest word (from the game's code; runtime-checked against a screenshot)."""
    d = mem.ds * 16
    r = mem.farptr(PL) + PL_SZ * n
    if mem.s(r + 0x7c) == 0:
        return star_name(mem, n) + ": " + gt_clean(gt_cstr(mem, d + 0x4c92, 20))
    t = mem.s(r + 0x20)
    if t == 0:
        return star_name(mem, n) + ": " + gt_clean(gt_cstr(mem, d + mem.w(d + 0x4cb8), 30))
    w = gt_clean(gt_cstr(mem, d + mem.w(d + 0x4cb8 + 2 * t), 20)) if 0 < t < 14 else "?"
    extra = {3: 0x4c6c, 1: 0x4c76}.get(mem.s(r + 0xb4))
    if extra:
        return "%s: %s, %s" % (star_name(mem, n), w, gt_clean(gt_cstr(mem, d + extra, 20)))
    # the panel also draws the planet's mineral word (DS table 0x4cd6 by
    # +0x28) or, for normal minerals, its growth word (table 0x4ce4 by +0x26), as the exploration report
    # picture in a screenshot shows; the choice rule is smov14_f1f9c and smov13_f197b.
    mi, gr = mem.s(r + 0x28), mem.s(r + 0x26)
    fo = mem.w(d + 0x4cd6 + 2 * mi) if mi != 2 and 0 <= mi < 7 else (mem.w(d + 0x4ce4 + 2 * gr) if 0 <= gr < 4 else 0)
    fw = gt_clean(gt_cstr(mem, d + fo, 20)) if fo else ""
    return "%s: %s%s, POP %d MAX" % (star_name(mem, n), w, (", " + fw) if fw else "", max(10, mem.s(r + 0x1e) - mem.s(r + 0x34)))

# ---------------------------------------------------------------- travel time (ETA), as the game counts it
# The send-ships and redirect panels print "ETA N TURNS" from smov11_f25b5: each turn a fleet makes
# `speed` moves of a 5-unit and a 6-unit step along the line (sm33_f0002), stopping its turn early in a
# nebula (smov8_f0f61). The line stepper's angle and cos/sin come from STARMAP's sm43 tables, read here
# from the running game's memory (found by sm43_f0303's opening bytes). Checked: this stepper
# rebuilds the game's whole star-distance table (2256 pairs) exactly.
_MV = {}
def _mv_tables(mem):
    if "ok" in _MV:
        return _MV["ok"]
    pat = bytes([0x55, 0x8b, 0xec, 0x06, 0x1e, 0x56, 0x57, 0x8b, 0x5e, 0x08, 0xba, 0x00, 0x00, 0x8b, 0x46, 0x06, 0x3d, 0x5b, 0x00])
    i = mem.m.find(pat)
    if i < 0:
        _MV["ok"] = None
        return None
    b = i - 0x303
    cb = lambda o: mem.m[b + o]
    cw = lambda o: mem.m[b + o] | (mem.m[b + o + 1] << 8)
    _MV["ok"] = dict(t24=[cb(0x24 + k) for k in range(23)], t0e=[cb(0x0e + k) for k in range(22)],
                     w11b=[cw(0x11b + 2 * k) for k in range(23)], wef=[cw(0xef + 2 * k) for k in range(22)],
                     sin=[cw(0x3b + 2 * a) for a in range(90)], cos=[cw(0x149 + 2 * (a - 1)) for a in range(1, 91)])
    return _MV["ok"]

def _mv_sub(T, a, b):
    if b == 0:
        return 90
    q = (a * 256) // b
    if q < 256:
        if q >= 0x67:
            return next((21 + k for k, t in enumerate(T["t24"]) if q < t), 43)
        return next((k - 1 for k, t in enumerate(T["t0e"]) if q < t), 21)
    if q >= 0x25b:
        return next((k - 1 + 0x43 for k, t in enumerate(T["w11b"]) if q < t), 90)
    return next((k - 1 + 0x2d for k, t in enumerate(T["wef"]) if q < t), 0x42)

def _mv_atan(T, dx, dy):
    if dx >= 0:
        return 360 - _mv_sub(T, -dy, dx) if dy < 0 else _mv_sub(T, dy, dx)
    return _mv_sub(T, -dy, -dx) + 180 if dy < 0 else 180 - _mv_sub(T, dy, -dx)

def _mv_mul(t, sp, neg):
    r = (t * sp) >> 16 if sp >= 0 else -((t * -sp) >> 16)
    return -r if neg else r

def _mv_cos(T, ang, sp):
    if ang < 91: a, neg = ang, 0
    elif ang < 181: a, neg = 180 - ang, 1
    elif ang < 271: a, neg = ang - 180, 1
    else: a, neg = 360 - ang, 0
    return (-sp if neg else sp) if a == 0 else _mv_mul(T["cos"][a - 1], sp, neg)

def _mv_sin(T, ang, sp):
    if ang < 91: a, neg = ang, 0
    elif ang < 181: a, neg = 180 - ang, 0
    elif ang < 271: a, neg = ang - 180, 1
    else: a, neg = 360 - ang, 1
    return (-sp if neg else sp) if a == 90 else _mv_mul(T["sin"][a], sp, neg)

def _mv_step(T, x, y, tx, ty, sp):
    if sp <= 0 or (x == tx and y == ty):
        return x, y
    dx, dy = tx - x, ty - y
    if abs(dx) > 255 or abs(dy) > 255:
        dx, dy = int(dx / 2), int(dy / 2)
    ang = _mv_atan(T, dx, dy)
    if x < tx:
        x = min(x + _mv_cos(T, ang, sp), tx)
    else:
        x = max(x + _mv_cos(T, ang, sp), tx)
    if y < ty:
        y = min(y + _mv_sin(T, ang, sp), ty)
    else:
        y = max(y + _mv_sin(T, ang, sp), ty)
    return x, y

def _in_nebula(mem, x, y):
    for i in range(max(0, min(mem.dg(0xcc7e), 4))):
        for j in range(4):
            o = 8 * i + 2 * j
            if mem.s(mem.ds * 16 + 0xcc46 + o) <= x <= mem.s(mem.ds * 16 + 0xcc26 + o) and \
               mem.s(mem.ds * 16 + 0xcc06 + o) <= y <= mem.s(mem.ds * 16 + 0xcbe6 + o):
                return True
    return False

def travel_eta(mem, speed, x0, y0, x1, y1):
    """Turns to arrive, as smov11_f25b5 counts them; None when the tables were not found."""
    T = _mv_tables(mem)
    if T is None:
        return None
    x, y, turns = x0, y0, 0
    while (x, y) != (x1, y1) and turns < 500:
        k = speed
        while k > 0:
            x, y = _mv_step(T, x, y, x1, y1, 5)
            x, y = _mv_step(T, x, y, x1, y1, 6)
            k = 0 if _in_nebula(mem, x, y) else k - 1
        turns += 1
    return turns

def send_eta_text(mem, src, dst):
    """The send-ships panel's bottom line (smov11_f0f6d): out of range (parsecs from your closest colony),
    STAR GATE, or ETA N TURNS at the slowest chosen design's speed (engine +1)."""
    if not (0 <= src < mem.dg(0xcb86) and 0 <= dst < mem.dg(0xcb86)) or src == dst:
        return []
    pl = mem.farptr(PL); r = lambda k, o: mem.s(pl + PL_SZ * k + o)
    if r(dst, 0x94) == 0 or (r(dst, 0x94) == 2 and mem.dg(0xd4ca) == 0):
        return ["The panel says the destination is out of range, %s parsecs from your closest colony." % own_range_parsecs(mem, dst)]
    if r(src, 0x64) and r(dst, 0x64) and r(src, 0x36) == 0 and r(dst, 0x36) == 0:
        return ["The panel says STAR GATE: both colonies have one, so the ships arrive next turn."]
    if mem.dg(0xd4b8) <= 0:
        return ["The panel shows no arrival time until ships are chosen."]
    t = mem.farptr(0xcb66); sp = 20
    for i in range(max(0, min(mem.dg(0xd4dc), 6))):
        k = mem.dg(0xd4de + 2 * i)
        if 0 <= k < 6 and mem.w(t + 0x44 * k + 0x2c) < sp and mem.s(mem.ds * 16 + 0xd4f8 + 2 * k) > 0:
            sp = mem.w(t + 0x44 * k + 0x2c)
    e = travel_eta(mem, sp + 1, r(src, 0xc), r(src, 0xe), r(dst, 0xc), r(dst, 0xe))
    if e is None:
        return []
    return ["Arrival: in %d turn%s (the panel's ETA; speed %d, the slowest chosen design)." % (e, "" if e == 1 else "s", sp + 1)]

def transport_panel_words(mem, g, src):
    """The transports panel's message (smov15_f0e42, compared with a screenshot): out of range,
    unexplored, too hostile, no colony there, or ETA (transport speed DG 0x7c0c) and the overcrowding
    warning. Our words, then the panel's own words as game text."""
    dst = g["sel"]; d = mem.ds * 16
    if not 0 <= dst < g["nstars"]:
        return []
    pl = mem.farptr(PL); r = lambda k, o: mem.s(pl + PL_SZ * k + o)
    S = lambda o: gt_clean(gt_cstr(mem, d + o, 120))
    R = lambda o: "".join(chr(c) if 32 <= c < 127 else " " for c in gt_cstr(mem, d + o, 120))
    L, T = [], []
    if dst == src:
        L.append("The panel asks you to pick a destination star."); T.append(S(0x5371))
    elif r(dst, 0x94) != 1:
        far_, rng = own_range_parsecs(mem, dst), mem.dg(0x7b9c)
        L.append("Out of range: the star is %s parsecs from your nearest colony; your ships reach %d." % (far_, rng))
        T += [S(0x511e), R(0x515b) + str(far_) + R(0x516f) + str(rng) + R(0x519e)]
    elif r(dst, 0x7c) == 0:
        L.append("The star is unexplored, so transports cannot go there yet."); T.append(S(0x51a8))
    elif r(dst, 0x20) < mem.dg(0x7b7a):
        L.append("Your people cannot yet live on this planet type, so they cannot land there.")
        T.append(R(0x5202) + gt_clean(gt_cstr(mem, d + mem.w(d + 0x4cb8 + 2 * r(dst, 0x20)), 24)).lower() + R(0x5225))
    elif r(dst, 0x36) == -1:
        L.append("No one lives there: a colony ship has to settle it first."); T.append(S(0x5253))
    else:
        if r(src, 0x64) and r(dst, 0x64) and r(src, 0x36) == r(dst, 0x36):
            L.append("Arrival: next turn through the star gates (the panel says STAR GATE)."); T.append(S(0x5105))
        else:
            e = travel_eta(mem, mem.dg(0x7c0c), r(src, 0xc), r(src, 0xe), r(dst, 0xc), r(dst, 0xe))
            if e is not None:
                L.append("Arrival: in %d turn%s (the panel's ETA)." % (e, "" if e == 1 else "s"))
                T.append(R(0x52c2) + str(e) + R(0x5116) + ("" if e == 1 else R(0x511c)))
        bonus = r(dst, 0x3a) if r(src, 0x36) == r(dst, 0x36) else 0
        if r(dst, 0x1e) < mem.dg(0xdd40) + bonus:
            L.append("Warning: the planet there can hold only %d (million); the extra people will be lost." % r(dst, 0x1e))
            T.append(R(0x52f0) + str(r(dst, 0x1e)) + R(0x531a))
        T.append(S(0x5324) if r(dst, 0x36) == 0 else S(0x534c))
    L.append("The panel also shows the destination's planet panel: " + ("population %d, bases %d." % (r(dst, 0x3a), r(dst, 0x5e))
             if r(dst, 0x36) >= 0 and (r(dst, 0x88) or r(dst, 0x36) == 0) else "as on the star map."))
    return L + [GT_HEAD] + gt_lines(T)

def own_range_parsecs(mem, n):
    """Least parsecs from star n to any of your colonies (smov11_f24c8 over the game's table)."""
    pl = mem.farptr(PL); tb = mem.farptr(0x7314)
    v = [mem.m[tb + n * 108 + j] for j in range(mem.dg(0xcb86)) if j != n and mem.s(pl + PL_SZ * j + 0x36) == 0]
    return min(v) if v else None

def other_panel_text(mem, g, n):
    """Star-map panel for a star that is not your colony (smov14_f18d9 + smov14_f386b, compared with the
    screenshots): the owner line (race + ' Colony', or 'Last Reported As A' over it when the star is
    not scanned now), population and bases (scanned now, or as last seen), the star-colour description for
    an unexplored star, and 'Range N Parsecs' from your nearest colony."""
    d = mem.ds * 16
    S = lambda o, k=24: gt_clean(gt_cstr(mem, d + o, k))
    R = lambda o: "".join(chr(c) if 32 <= c < 127 else " " for c in gt_cstr(mem, d + o, 24))   # keeps edge spaces
    pl = mem.farptr(PL); r = pl + PL_SZ * n
    f = lambda o: mem.s(r + o)
    L, T = [], [starmap_panel_gt(mem, n)]
    if f(0x7c) == 0:
        T.append(S(mem.w(d + 0x4caa + 2 * f(0x10)), 300))
    else:
        o = f(0x36)
        if f(0x88) == 0 and (o == -1 or mem.dg(0x787a + 2 * o) == 0):
            o = mem.s(mem.farptr(0x772e) + 2 * n)
        if o == -1:
            # smov14_f18d9: an explored star with no colony gets the panel picture that reads NO COLONIES
            # (a picture, not text; checked against a screenshot of a new game)
            L.append("No colony there (the panel's banner says so).")
        if o > 0 or (o == 0 and f(0xb4) == 3):
            if f(0x88):
                L.append("Owner: empire %d; population %d, bases %d (scanned now)." % (o, f(0x3a), f(0x5e)))
                T.append(race_name(mem, o) + R(0x4fb1))
            else:
                L.append("Owner: empire %d, as last reported; population %d, bases %d then." % (o, mem.s(mem.farptr(0x772a) + 2 * n), mem.s(mem.farptr(0x7722) + 2 * n)))
                T.append(S(0x4fb9) + " " + race_name(mem, o) + R(0x4fb1))
    # range: smov14_f386b; the game's own star-to-star parsec table (far DG 0x7314, 108 bytes a row,
    # filled by sm1_f13b5), least over your colonies (checked against screenshots on 4 stars)
    own = [i for i in range(g["nstars"]) if mem.s(pl + PL_SZ * i + 0x36) == 0]
    tb = mem.farptr(0x7314)
    dist = lambda a, b: mem.m[tb + a * 108 + b]
    if own:
        rng = min(dist(n, j) for j in own)
        L.append("Range from your nearest colony: %d parsec%s." % (rng, "" if rng == 1 else "s"))
        T.append(R(0x5093) + str(rng) + R(0x509a) + ("" if rng == 1 else R(0x4fa2)))
    return L + [GT_HEAD] + gt_lines(T)

def starmap_panel_gt(mem, n):
    """The star map's planet panel words, as smov14_f1f9c draws them (from the game's code): star name, then
    UNEXPLORED, or NO HABITABLE PLANETS, or the planet-type word, an event or unrest word or the
    minerals/special word, and POP N MAX (with + when your colony can still be terraformed)."""
    d = mem.ds * 16
    S = lambda o: gt_clean(gt_cstr(mem, d + o, 24))
    P = lambda t, k: gt_clean(gt_cstr(mem, d + mem.w(d + t + 2 * k), 24))
    r = mem.farptr(PL) + PL_SZ * n
    f = lambda o: mem.s(r + o)
    if f(0x7c) == 0:
        return S(0x5028)   # the panel draws no star name over an unexplored star (checked against a screenshot)
    if f(0x20) == 0:
        return star_name(mem, n) + ": " + S(0x4fcc) + " " + S(0x4ecd)
    parts = [P(0x4cb8, f(0x20))] if 0 < f(0x20) < 14 else ["?"]
    ev = mem.farptr(0x778c)
    e = lambda o: mem.s(ev + o)
    if e(0x2c) and e(0x30) == n: parts.append(S(0x4fd9))
    elif e(0x3a) and e(0x3e) == n: parts.append(S(0x4fe0))
    elif e(0x56) and e(0x5a) == n: parts.append(S(0x4fe5))
    elif e(0x62) and e(0x66) == n: parts.append(S(0x4feb))
    elif f(0xb4) == 3: parts.append(S(0x4ff3))
    elif f(0xb4) == 1: parts.append(S(0x4ffd))
    elif e(0x44) and e(0x48) == n: parts.append(S(0x5004))
    else:
        w = P(0x4ce4, f(0x26)) if f(0x28) == 2 else P(0x4cd6, f(0x28))
        if w:
            parts.append(w)
        plus = f(0x36) == 0 and f(0x1e) < f(0x1c) + mem.dg(0x7b7e) and f(0x1e) < 300
        j = f(0x1e) if mem.dg(0x786e) == 2 else f(0x1e) - f(0x34)
        parts.append("POP %d%s MAX" % (max(j, 10), "+" if plus else ""))
    return star_name(mem, n) + ": " + ", ".join(p for p in parts if p)

def sab_xy(mem, j):
    """Screen box of star J on the sabotage map (smov13_f0000: x = fc*0xd7/width+5, y = fe*0xab/height+5)."""
    r = mem.farptr(PL) + j * PL_SZ
    return (mem.s(r + 0xc) * 0xd7 // max(1, mem.dg(0xcb7e)) + 5, mem.s(r + 0xe) * 0xab // max(1, mem.dg(0xcb7c)) + 5)

def screen_sabotage(mem, F, g):
    """Spies can sabotage: choose a target (smov13_f0000, drawn by smov13_f0648; from the game's code,
    runtime-checked against a screenshot). A map of the victim's colonies, one hot box per colony; picking a box selects
    it. Buttons: 227,147 missile bases, 267,147 factories, 227,163 incite a revolt (offered only while the
    selected colony is not already in revolt). Escape, or a right click, sabotages factories (the game sets
    the target kind to factories on -1)."""
    acts = []
    vic = mem.dg(0xd546)
    for j in range(max(0, min(mem.dg(0xcb86), 108))):
        r = mem.farptr(PL) + j * PL_SZ
        if mem.s(r + 0x36) != vic:
            continue
        x, y = sab_xy(mem, j)
        i = at(F, 7, x - 1, y - 1)
        if i is not None:
            acts.append(A("select star %d as the target" % j, "ANS %d" % i))
    for x, y, lab in ((0xe3, 0x93, "sabotage missile bases at the selected star"),
                      (0x10b, 0x93, "sabotage factories at the selected star"),
                      (0xe3, 0xa3, "incite a revolt at the selected star")):
        i = at(F, 0, x, y)
        if i is not None:
            acts.append(A(lab, "ANS %d" % i))
    acts.append(A("escape (the game treats this as: sabotage factories at the selected star)", "ESC"))
    return acts

def sabotage_target_text(mem, g):
    vic, j = mem.dg(0xd546), mem.dg(0xd54e)
    L = ["Your spies can sabotage empire %d. The map shows that empire's colonies; one is selected." % vic]
    stars = [k for k in range(max(0, min(mem.dg(0xcb86), 108))) if mem.s(mem.farptr(PL) + k * PL_SZ + 0x36) == vic]
    L.append("  Its colonies on the map: %s." % ", ".join("star %d" % k for k in stars))
    if 0 <= j < 108:
        r = mem.farptr(PL) + j * PL_SZ
        if mem.s(r + 0x88) != 0:
            pop, fac, bas, how = mem.s(r + 0x3a), mem.s(r + 0x3e), mem.s(r + 0x5e), "scanned now"
        else:
            k = 2 * j
            pop, fac, bas = mem.s(mem.farptr(0x772a) + k), mem.s(mem.farptr(0x7726) + k), mem.s(mem.farptr(0x7722) + k)
            how = "the panel marks these as the last report"
        s = next((s for s in g["stars"] if s["n"] == j), None)
        kind = planet_facts(s) if s and s.get("explored") else "unexplored (the panel shows no planet type)"
        nums = ", ".join("%s %d" % (w, v) for w, v in (("population", pop), ("factories", fac), ("missile bases", bas)) if v > 0)
        L.append("  Selected: star %d at %d,%d: %s; %s (%s)." % (j, mem.s(r + 0xc), mem.s(r + 0xe), kind,
                                                               nums or "no figures shown", how))
        if mem.s(r + 0xb4) != 0:
            L.append("  The selected colony is already in revolt or unrest, so inciting a revolt is not offered.")
    L.append("  The page does not say how many saboteurs got in or how much they will destroy.")
    if not GT_OFF and 0 <= j < 108:
        L += gt_lines(["Selected planet panel: " + planet_panel_gt(mem, j)])
    return L

def screen_sabresult(mem, F, g):
    """Sabotage result (smov13_f0a3e, drawn by smov13_f0c82; from the game's code). One OK button at 227,163
    when there is no frame choice; when your spies framed another race (DG 0xd548 not 0) two buttons choose
    which race takes the blame: 50,106 the first, 122,106 the second."""
    acts = []
    if mem.dg(0xd548) != 0:
        for x, y, v in ((0x32, 0x6a, 0xd542), (0x7a, 0x6a, 0xd540)):
            i = at_any(F, x, y)
            if i is not None:
                acts.append(A("frame empire %d for the sabotage" % mem.dg(v), "ANS %d" % i))
    i = at_any(F, 0xe3, 0xa3)
    if i is not None:
        acts.append(A("continue (close the result)", "ANS %d" % i))
    if not acts:
        acts = [A("continue", "ANS %d" % i) for i in sorted(F)][:1]
    return acts

def sabotage_result_text(mem, g):
    """Rebuilds the result sentence the way smov13_f0c82 builds it (fixed words from STARMAP's data,
    race names, counts), for showing as game text."""
    d = mem.ds * 16
    def S(o): return gt_cstr(mem, d + o, 80).decode("ascii", "replace")
    vic, who, kind, n, j = mem.dg(0xd546), mem.dg(0xd544), mem.dg(0xd54c), mem.dg(0xd54a), mem.dg(0xd54e)
    r = mem.farptr(PL) + j * PL_SZ if 0 <= j < 108 else None
    head = race_name(mem, vic) + S(0x4a17)
    if who == -1:
        b = S(0x4a69)
    else:
        b = (S(0x4a75) if who == 0 else race_name(mem, who)) + S(0x4a7a)
    if r is not None and n > 0:
        if kind == 2:
            if mem.s(r + 0xb4) == 3:
                b += S(0x4a81)
            else:
                pop = mem.s(r + 0x3a)
                pct = str(mem.s(r + 0xb2) * 100 // pop) if pop else "0"
                b += S(0x4a94) + str(n) + S(0x4a9e) + S(0x4aa6) + pct + S(0x4ab9)
        else:
            b += S(0x4abc) + str(n)
            if kind == 0:
                b += S(0x4ac8) if n > 1 else S(0x4ad3)
            else:
                b += S(0x4adc) + (S(0x4a17) if n > 1 else "")
    elif r is not None:
        b += S(0x4aea)
        if kind == 0 and mem.s(r + 0x3e) == 0:
            b = S(0x4af3)
        elif kind == 1 and mem.s(r + 0x5e) == 0:
            b = S(0x4b0c)
        if kind == 2:
            b += S(0x4b29)
    L = ["Sabotage result at star %d (%s colony; the target was %s)." % (
        j, "your" if vic == 0 else "empire %d's" % vic, {0: "factories", 1: "missile bases", 2: "a revolt"}.get(kind, "?"))]
    if kind in (0, 1):
        L.append("  Destroyed: %d %s." % (n, {0: "factories", 1: "missile bases"}[kind]) if n > 0 else "  Nothing was destroyed (the page's reason is below).")
    if who == -1:
        L.append("  The saboteurs are not named (unknown spy).")
    elif who > 0:
        L.append("  The sentence names empire %d as the saboteurs." % who)
    if r is not None:
        L.append("  The colony now: population %d, factories %d, missile bases %d (as the page shows them)."
                 % (mem.s(r + 0x3a), mem.s(r + 0x3e), mem.s(r + 0x5e)))
    if mem.dg(0xd548) != 0:
        L.append("  Your spies can frame another empire for it: empire %d or empire %d." % (mem.dg(0xd542), mem.dg(0xd540)))
    texts = [head, b]
    if r is not None:
        texts.insert(0, "Planet panel: " + planet_panel_gt(mem, j))
    if mem.dg(0xd548) != 0:
        texts += [S(0x4b46), S(0x4b80) + " " + race_name(mem, mem.dg(0xd542)) + S(0x4a17) + " / "
                  + race_name(mem, mem.dg(0xd540)) + S(0x4a17)]
    return L + [GT_HEAD] + gt_lines(texts)

def screen_theft(mem, F, g):
    """Enemy espionage notice (smov13_f17e3, drawn by smov13_f185e; from the game's code): a rival's spies
    stole one of your technologies. One full-screen hot area; any click closes it."""
    return [A("close the notice", "ANS %d" % i) for i in sorted(F)][:1]

def theft_text(mem, g):
    d = mem.ds * 16
    e, area, num = mem.dg(0xd51a), mem.dg(0xd518), mem.dg(0xd516)
    L = ["Empire %d's spies stole one of your technologies (%s area)." % (e, TECHFIELD[area] if 0 <= area < 6 else "?")]
    nm = gt_clean(tech_words(area, num)[0])
    L += [GT_HEAD] + gt_lines([race_name(mem, e) + gt_clean(gt_cstr(mem, d + 0x4c15, 20)),
                               race_name(mem, e) + gt_clean(gt_cstr(mem, d + 0x4c20, 40)) + " " + nm])
    return L

def screen_scrapbases(mem, F, g):
    """Scrap-missile-bases dialog (smov17_f278b; from the game's code, runtime-checked). Opened by the
    star map's missile-bases key for the selected colony. First button (66,97) and escape close with no
    change; second button (122,97) scraps the shown share; hot areas 66,83 / 122,83 step the share by 2."""
    acts = []
    for (x, y, kind, lab) in ((66, 97, 0, "close and keep every base (no change)"),
                              (122, 97, 0, "scrap the number of bases the dialog shows"),
                              (66, 83, 7, "lower the share to scrap by 2%"),
                              (122, 83, 7, "raise the share to scrap by 2%")):
        f = at(F, kind, x, y)
        if f is None:
            f = at_any(F, x, y)
        if f is not None:
            acts.append(A(lab, "ANS %d" % f))
    for f in by_kind(F, (6,)):
        acts.append(A("set the share to scrap (0..100%)", "SLIDER %d {a}" % f["i"], "value"))
    return acts

# ---------------------------------------------------------------- start-up program (ORION.EXE)
def screen_opening(mem, F, g):
    """Opening pictures (ov0_f0000): one full-screen hot area; answering it skips on (runtime-checked)."""
    f = next((f["i"] for f in F.values() if f["kind"] == 7 and f["x0"] == 0 and f["y0"] == 0), None)
    return [A("skip the opening pictures", "ANS %d" % f)] if f is not None else []

SETUP_ROWS = ((0x1d, 0x144, 4, "galaxy size"), (0x44, 0xae, 5, "difficulty"), (0x6b, 0x1da, 5, "number of opponents"))

def setup_values(F):
    """The settings screen draws each choice as a picture whose index is the button's label word
    (+0x16): base + 15 * value (ov3_f0000, from the game's code; runtime-checked against the default 430)."""
    out = []
    for y, base, n, lab in SETUP_ROWS:
        f = at(F, 0, 175, y)
        v = (F[f]["lo"] - base) // 15 if f else None
        out.append((f, v, n, lab))
    return out

def setup_text(mem, F):
    L = ["New-game settings (as the screen shows them; our wording, not the game's):"]
    for f, v, n, lab in setup_values(F):
        if v is None or not 0 <= v < n:
            L.append("  %s: not read" % lab); continue
        if lab == "galaxy size":
            L.append("  galaxy size: %d of 4 (1 = smallest, 4 = largest)" % (v + 1))
        elif lab == "difficulty":
            L.append("  difficulty: %d of 5 (1 = lowest, 5 = highest)" % (v + 1))
        else:
            L.append("  number of opponents: %d (1 to 5)" % (v + 1))
    L.append("  Each button steps its choice on by one and wraps round. OK goes on to the race list;"
             " Cancel or Escape goes back to the main menu. Changed settings are kept and written to CONFIG.MOO either way.")
    return L

def screen_settings(mem, F, g):
    """New-game settings (ov3_f0000; runtime-checked): three stepping buttons at x 175, y 29/68/107,
    Cancel at 90,147 and OK at 161,147 (runtime-checked);
    Escape is a key field (kind 7, no box) that leaves like Cancel."""
    acts = []
    for f, v, n, lab in setup_values(F):
        if f: acts.append(A("step the %s on by one" % lab, "ANS %d" % f))
    f = at(F, 0, 161, 147)
    if f: acts.append(A("accept these settings and go on to choose a race (OK)", "ANS %d" % f))
    f = at(F, 0, 90, 147)
    if f: acts.append(A("cancel (back to the main menu)", "ANS %d" % f))
    acts.append(A("press Escape (back to the main menu, like Cancel)", "ESC"))
    return acts

def dgstr(mem, off, n=24):
    raw = mem.m[mem.ds * 16 + off: mem.ds * 16 + off + n]
    return raw.split(b"\0")[0].decode("ascii", "replace")

PICKS = {0x1e62: "race", 0x1e6e: "banner colour"}

def pick_rows(mem, F):
    """New-game pick list (ov2_f0000; runtime-checked): kind 10 rows at x 10, one per item,
    +0x16 = DGROUP offset of the item's text, +0x18 = item index; a disabled kind 10 row is the title."""
    title = next((f for f in F.values() if f["kind"] == 10 and not f["en"]), None)
    what = PICKS.get(title["lo"] & 0xffff, "item") if title else "item"
    rows = sorted((f for f in F.values() if f["kind"] == 10 and f["en"] and f["boxed"]), key=lambda f: f["y0"])
    return what, rows

def pick_text(mem, F):
    what, rows = pick_rows(mem, F)
    L = ["Choose your %s (the list as the screen shows it; names printed here only, never logged):" % what]
    for k, f in enumerate(rows, 1):
        L.append("  %d. %s" % (k, dgstr(mem, f["lo"] & 0xffff).strip()))
    if what == "race":
        # ov2_f02b2 draws the highlighted race's portrait and three lines of words from ORION DG 0x1018,
        # 0x1112, 0x120c (0x19 bytes per race, by list index). Each race's lines are given here, so a
        # player who chooses by number has what a sighted player gets by moving the highlight.
        L.append("  The screen shows a portrait of the highlighted race and a short description of it; the descriptions:")
        d = []
        for k, f in enumerate(rows):
            words = " ".join(gt_clean(gt_cstr(mem, mem.ds * 16 + base + k * 0x19, 0x19)) for base in (0x1018, 0x1112, 0x120c))
            d.append("%d. %s: %s" % (k + 1, dgstr(mem, f["lo"] & 0xffff).strip(), re.sub(" +", " ", words).strip()))
        L += ["  " + GT_HEAD] + gt_lines(d)
    L.append("  Escape leaves the new game and goes back to the main menu.")
    return L

def screen_pick(mem, F, g):
    what, rows = pick_rows(mem, F)
    acts = [A("choose %s %d in the list" % (what, k), "ANS %d" % f["i"]) for k, f in enumerate(rows, 1)]
    acts.append(A("press Escape (leave the new game, back to the main menu)", "ESC"))
    return acts

SCREENS = {
    "smov21_f02c6": ("galaxy status report", screen_news),
    "sm10_f16ee": ("new technology question", screen_techask),
    "sm10_f04ee": ("new technology message", screen_tech),
    "sm3_f1636": ("new ships report", screen_built),
    # sm3_f05f6 shows the message that sm3_f040f builds in DG 0xdf24
    # when your ships orbit a star that has fallen out of supply range; the ships are removed (from the game's code
    # from the game's code, seen at runtime). One full-screen box; any click goes on.
    "sm3_f05f6": ("your fleet was lost: cut off from supply", lambda mem, F, g: [A("continue", "ANS %d" % i) for i in sorted(F)][:1]),
    "sm5_f0687": ("orbital bombardment report", lambda mem, F, g: [A("continue", "ANS %d" % i) for i in sorted(F)][:1]),
    "smov5_f0473": ("space combat", screen_combat),
    "sm8_f1030": ("space combat notice", screen_combatnotice),
    "smov12_f2c17": ("copy check from the printed manual (answer withheld by construction)", screen_copycheck),
    "sm10_f09f7": ("choose next research project", screen_newresearch),
    "sm4_f042d": ("exploration report", screen_explore),
    "smov19_f05a1": ("colony landing scene", screen_landing),
    "smov14_f0000": ("star map", screen_starmap),
    "smov12_f0cd6": ("fleet list", screen_fleetlist),
    "smov2_f0000": ("ship design", screen_design),
    "smov12_f179e": ("ship designs list (pick one to scrap)", screen_scrappick),
    "smov12_f1d1b": ("scrap a design: confirm", screen_scrapconfirm),
    "smov12_f2b15": ("all six design slots are full", screen_sixfull),
    "smov17_f278b": ("scrap missile bases (how many)", screen_scrapbases),
    "smov13_f1436": ("spies succeeded: choose what to steal", screen_steal),
    "smov13_f0000": ("spies can sabotage: choose a target", screen_sabotage),
    "smov13_f0a3e": ("sabotage result", screen_sabresult),
    "smov13_f17e3": ("rival spies stole a technology", screen_theft),
    "sm5_f0332": ("bomb the enemy colony your ships orbit?", screen_bombask),
    # (runtime-checked: after accepting a High Council ruling that elected empire 1, STARMAP ended
    # and ORION ran this scene; ov1_f08c5 from the game's code: timed picture sequence, up to 380 ticks or a click/key)
    "ov1_f08c5": ("ending scene (seen after accepting a council ruling for another empire)",
                  lambda mem, F, g: [A("continue (skip the rest of the scene)", "ANS %d" % i) for i in sorted(F)][:1]),
    # (runtime-checked: on the war branch after refusing a council ruling, STARMAP ended and ORION ran this scene.
    # From the game's code: the start-up program's "1" ending (s1_f009 case 1 -> ov1_f067d), which the star map
    # asks for in three places: your empire has no colonies left that are not in revolt (sm3_f1c29), your own
    # government was overthrown by revolt (sm7_f0866), or the copy check was failed (sm3_f2df2; in the version
    # this set supports, the copy check's answer test at ov12+0x2e95 goes to the pass path either way, so that
    # route does not occur). The scene is pictures only: 186 ticks of animation from WINLOSE.LBX, one
    # full-screen hot area that a click or key ends.)
    "ov1_f067d": ("ending scene (seen when your empire has lost the game)",
                  lambda mem, F, g: [A("continue (skip the rest of the scene)", "ANS %d" % i) for i in sorted(F)][:1]),
    "smov3_f12ae": ("ship design: armour list", screen_picker),
    "smov3_f172b": ("ship design: shield list", screen_picker),
    "smov3_f1cf6": ("ship design: computer list", screen_picker),
    "smov3_f22c1": ("ship design: ECM list", screen_picker),
    "smov3_f2888": ("ship design: engine list", screen_picker),
    "smov3_f2f6d": ("ship design: manoeuvre list", screen_picker),
    "smov3_f359c": ("ship design: weapon list", screen_picker),
    "smov3_f3f38": ("ship design: special list", screen_picker),
    "smov17_f0000": ("races screen", screen_races),
    "smov19_f0a59": ("ground combat", screen_ground),
    "smov10_f45eb": ("diplomat message", screen_diplo),
    "smov10_f0000": ("audience", screen_audience),
    "smov17_f1597": ("status page", screen_status),
    "smov17_f1d63": ("race report", screen_report),
    "smov8_f0000": ("galaxy overview", screen_galaxy),
    "ov0_f0000": ("opening pictures (start-up)", screen_opening),
    "ov3_f0000": ("new-game settings", screen_settings),
    "ov2_f0000": ("new-game pick list", screen_pick),
    "smov8_f0fe4": ("planet close-up", screen_closeup),
    "smov15_f0000": ("ship relocation", screen_reloc),
    "smov18_f0000": ("High Council", screen_council),
    "smov12_f0000": ("transport in flight", lambda mem, F, g: map_panel_acts(mem, F, g)),
    "smov12_f22ac": ("rival ships in orbit", lambda mem, F, g: map_panel_acts(mem, F, g)),
    "smov15_f07b6": ("troop transports", screen_transport),
    "smov17_f2b23": ("spies caught", screen_spies),
    "smov1_f0000": ("game menu", screen_gamemenu),
    "smov1_f0675": ("save game slots", screen_saveslots),
    "smov1_f0319": ("load game slots", screen_loadslots),
    "smov9_f0000": ("planets list", screen_planets),
    "smov9_f138c": ("research", screen_research),
    "smov11_f0000": ("send ships", screen_send),
    "smov11_f354b": ("send ships", screen_send),
    "smov11_f2649": ("redirect fleet", screen_redirect),
}

# ---------------------------------------------------------------- printing
ENV = {1: "radiation-blasted", 2: "poison air", 3: "scorching", 4: "lifeless rock", 5: "frozen",
       6: "bare rock", 7: "marginal", 8: "sandy", 9: "grassland", 10: "dry", 11: "water world",
       12: "rainforest", 13: "earth-like"}
MINERAL = {0: "very poor minerals", 1: "poor minerals", 3: "ruins of an old civilisation", 4: "rich minerals",
           5: "very rich minerals", 6: "unique find"}
GROWTH = {0: "harsh for life", 1: None, 2: "good for growth", 3: "ideal for life"}

def planet_facts(s):
    """Explored-planet facts in our own words, from the same fields the game's planet panel draws."""
    if not s["explored"]:
        return None
    if not s.get("env"):
        return "no planet fit to settle"
    out = ["class %d (%s)" % (s["env"], ENV.get(s["env"], "?")), "max population %d" % s["maxpop"]]
    kind, v = s["feature"]
    lab = GROWTH.get(v) if kind == "growth" else MINERAL.get(v, "mineral grade %d" % v)
    if lab:
        out.append(lab)
    if s.get("unrest") == 3:
        out.append("in revolt")
    elif s.get("unrest") == 1:
        out.append("unrest")
    if s.get("event"):
        out.append(s["event"])
    return ", ".join(out)

def snapshot_text(g, screen, mem):
    L = []
    sel_txt = "Selected star %d" % g["sel"]
    # the rival fleet and transport panels (smov11_f2649, smov12_f0000)
    # set the map selection to the item's destination, but draw that destination only for your own
    # items or with the scanner flag 0x7b8c (from the game's code). Keep it hidden otherwise; show the
    # selection the map had before the panel opened (saved at 0x74c6).
    if screen in ("redirect fleet", "transport in flight") and mem.dg(0x7b8c) == 0:
        rec = (mem.farptr(FL) + mem.dg(0x74d8) * FL_SZ) if screen == "redirect fleet" else (mem.farptr(TR) + mem.dg(0x74d8) * TR_SZ)
        if mem.s(rec) != 0:
            sel_txt = "Selected star %d (the map's selection before this panel opened)" % mem.dg(0x74c6)
    L.append("Turn %d. Stars %d, empires %d. %s. Reserve %d." % (
        g["turn"], g["nstars"], g["nemp"], sel_txt, g["reserve"]))
    own = [s for s in g["stars"] if s["own"]]
    L.append("Your colonies:")
    for s in own:
        L.append("  star %d at %d,%d: population %d, factories %d, spending %s (locked %s), building design %d" % (
            s["n"], s["x"], s["y"], s["pop"], s["fact"], "/".join(map(str, s["sliders"])),
            "".join("L" if k else "-" for k in s["locks"]), s["build"] + 1)
            + (", new ships gather at star %d" % s["reloc"] if s.get("reloc", s["n"]) != s["n"] else "")
            + (", troops ordered: %d to star %d" % (s["tr_n"], s["tr_to"]) if s.get("tr_n") else ""))
    # own design slots by number and name (empire 0's block at far DG 0xcb66, 0x44 per design;
    # count DG 0x7c0e). Names are the player's own; printed, never logged.
    dt = mem.farptr(0xcb66)
    nd = max(0, min(mem.dg(0x7c0e), 6))
    L.append("Your ship designs (%d of 6 slots): %s" % (nd, "; ".join(
        "%d %s" % (k + 1, mem.m[dt + 0x44 * k: dt + 0x44 * k + 12].split(b"\0")[0].decode("latin-1")) for k in range(nd))))
    L.append("Your fleets:")
    for f in g["fleets"]:
        if f["own"]:
            # runtime-found: a fleet that retreated from combat showed 0x201 here; the high byte is
            # read as a retreat mark (inference), the low byte is the speed
            L.append("  fleet %d at %d,%d heading to star %d, speed %d%s, ships by design %s" % (
                f["n"], f["x"], f["y"], f["dest"], f["speed"] & 0xff,
                ", retreating" if f["speed"] & 0xff00 else "", "/".join(map(str, f["counts"]))))
    for s, row in sorted(g["orbit"].items()):
        L.append("  in orbit at star %d: ships by design %s" % (s, "/".join(map(str, row))))
    for t in g["trans"]:
        if "owner" not in t:
            L.append("  transport %d at %d,%d heading to star %d" % (t["n"], t["x"], t["y"], t["dest"]))
    riv = [f for f in g["fleets"] if not f["own"]]
    if riv:
        L.append("Rival fleets you can see:")
        for f in riv:
            L.append("  empire %d fleet at %d,%d, %d ships" % (f["owner"], f["x"], f["y"], f["ships"]))
    rt = [t for t in g["trans"] if "owner" in t]
    if rt:
        L.append("Rival troop transports the map shows (destination not drawn):")
        for t in rt:
            L.append("  empire %d transports at %d,%d" % (t["owner"], t["x"], t["y"]))
    if g.get("rorbit"):
        L.append("Rival ships in orbit the map shows (stars in scanner range; the map shows who, not how many):")
        L.append("  " + "; ".join("star %d: %s" % (n, ", ".join("empire %d" % e for e in es)) for n, es in sorted(g["rorbit"].items())))
    seen = [s for s in g["stars"] if "seen_owner" in s]
    if seen:
        L.append("Rival colonies (owner as the map colours the star's name):")
        for s in seen:
            if "seen_pop" not in s:
                L.append("  star %d: empire %d, unexplored (the panel shows no numbers)" % (s["n"], s["seen_owner"]))
            else:
                L.append("  star %d: empire %d, population %d, bases %d (%s)" % (
                    s["n"], s["seen_owner"], s["seen_pop"], s["seen_bases"],
                    "scanned now" if s["scanned"] else "as last seen"))
    L += nebula_text(mem, g)
    L.append("Stars (number: position; e = explored; r = within reach; x = reachable only with extended range; g = the map draws a star gate there):")
    row = []
    for s in g["stars"]:
        gate = "g" if mem is not None and mem.s(mem.farptr(PL) + PL_SZ * s["n"] + 0x64) != 0 else ""
        row.append("%d:%d,%d%s%s%s" % (s["n"], s["x"], s["y"], "e" if s["explored"] else "", {1: "r", 2: "x"}.get(s["inrange"], ""), gate))
    for k in range(0, len(row), 8):
        L.append("  " + "  ".join(row[k:k + 8]))
    # the map view's corner in galaxy units (DG 0x7714 x, 0x7712 y; the view is 108 by 86
    # units, as the star hot areas at (x - vx) * 2 + 6 show). A player sees which part of the map is up.
    L.append("Map view: galaxy x %d to %d, y %d to %d (a view-move click on cell x y centres the view on that cell)." % (
        mem.dg(0x7714), mem.dg(0x7714) + 107, mem.dg(0x7712), mem.dg(0x7712) + 85))
    ex = [s for s in g["stars"] if s["explored"]]
    if ex:
        L.append("Explored stars, as the planet panel shows them:")
        for s in ex:
            L.append("  star %d: %s" % (s["n"], planet_facts(s)))
    r = g["research"]
    L.append("Research spending by area: %s (locked %s)" % (
        "/".join(map(str, r["alloc"])), "".join("L" if k else "-" for k in r["locks"])))
    return L

def slot_extra(name, mem):
    if name == "load game slots (start-up)":
        cs = config_slots()
        if cs is None:
            return ["Save slots: the slot table could not be read."]
        out = ["Save slots (names are the ones players typed):"]
        for i, (used, nm) in enumerate(cs):
            out.append("  slot %d: %s%s" % (i + 1, "in use" if used else "empty", (", named %r" % nm) if used else ""))
        out.append("The chosen row is not read on this screen; choose a slot before loading.")
        return out
    if name not in ("save game slots", "load game slots"):
        return []
    out = ["Save slots (names are the ones players typed):"]
    for i, (used, nm) in enumerate(slot_names(mem)):
        out.append("  slot %d: %s%s" % (i + 1, "in use" if used else "empty", (", named %r" % nm) if used else ""))
    sel = mem.dg(0xce28)
    if name == "save game slots":
        n = mem.dgu(STARMAP["cnt"]); t = mem.farptr(STARMAP["tbl"]); rows = []
        for i in range(1, min(n, 40)):
            e = t + i * 0x26
            if mem.w(e + 8) == 4:
                p = mem.ss * 16 + mem.w(e + 0x16)
                rows.append(mem.m[p:p + 20].split(b"\0")[0].decode("ascii", "replace"))
        if rows:
            out.append("Names on this screen now (saved only by OK): " + "; ".join(
                "slot %d %r" % (k + 1, r) for k, r in enumerate(rows)))
        out.append("Chosen slot: %s." % ("none" if sel < 0 else str(sel + 1)))
    else:
        used = [i for i, (u, _) in enumerate(slot_names(mem)) if u]
        out.append("Chosen: %s." % ("slot %d" % (used[sel] + 1) if 0 <= sel < len(used) else "none"))
    return out

# ---------------------------------------------------------------- colony panel
# The star map's colony panel shows production, population, bases and a result word beside each spending
# bar ("2 Y", "UPGRD", "3.5/Y", "CLEAN", "+4 POP", "664 RP" ...). smov14_f23dc draws them; this is a port
# of that routine and the helpers it calls (sm2_f0000, sm2_f21a0 with smov3_f0714/f07cd/f08fc/f09af/f0a2b,
# sm2_f0b41, sm2_f0cf9, sm2_f0d9d; from the game's code). Everything here is what the panel shows.
def _ci(v):
    v &= 0xffff
    return v - 0x10000 if v & 0x8000 else v

def _cdiv(a, b):
    if b == 0:
        return 0
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q

def _dgw(mem, off):
    return mem.dg(off)

def _lvl_factor(mem, lev):
    return mem.dg(0x26e2 + 2 * lev) if lev < 50 else 3

def _knows(mem, area, n):
    return n in known_list(mem, area)

def base_cost(mem):
    """sm2_f21a0(0): cost of one missile base for you."""
    lv = lambda a: mem.dg(0x7ba0 + 2 * a)
    # smov3_f0a2b(construction level, 0)
    k = 0
    for i in range(14):
        if _knows(mem, 1, mem.dg(0x1c58 + 22 * i)):
            k = i
    if k:
        k -= 1
    t1 = _cdiv(_lvl_factor(mem, lv(1)) * (mem.dg(0x269a) + mem.dg(0x1c4a + 22 * k)), 1500)
    t2 = _cdiv(mem.dg(0x0e8c + 48 * mem.dg(0x7b74)) * _lvl_factor(mem, lv(5)) * 9, 1000) + 1
    t3 = _cdiv(mem.dg(0x1d7e + 30 * mem.dg(0x7b70)) * _lvl_factor(mem, lv(2)), 1000) + _cdiv(mem.dg(0x1d8e + 30 * mem.dg(0x7b70)), 10)
    t4 = _cdiv(mem.dg(0x1a86 + 30 * mem.dg(0x7b72)) * _lvl_factor(mem, lv(0)), 1000) + _cdiv(mem.dg(0x1a76 + 30 * mem.dg(0x7b72)), 10)
    k = 0
    for i in range(11):
        a = mem.dg(0x1f36 + 30 * i)
        if a <= lv(0) and _knows(mem, 0, a):
            k = i
    t5 = _cdiv(mem.dg(0x1f32 + 30 * k) * _lvl_factor(mem, lv(0)), 1000) + _cdiv(mem.dg(0x1f22 + 30 * k), 10)
    r = _cdiv((t1 + t2 + t3 + t4 + t5) * 6, 10)
    return max(r, 50)

def colony_panel(mem, c):
    """Returns (production, total, pop, bases, [5 result tuples]) for your colony at star C.
    A result tuple is (word code, number or None); word codes are DS string offsets."""
    r = mem.farptr(PL) + c * PL_SZ
    f = lambda o: mem.s(r + o)
    race = mem.dg(0x786e)
    g = lambda o: mem.dg(o)
    def minerals(v):
        k = f(0x28)
        return {0: _cdiv(v, 3), 1: _cdiv(v, 2), 4: v * 2, 5: v * 3}.get(k, v)
    prod = f(0x40)
    dz = mem.farptr(0xcb66)
    slot = f(0x5a)
    def cost(k):
        return mem.s(dz + 0x44 * k + 0x14)
    out = []
    # ship
    l16 = _ci(minerals(_ci(prod * f(0x50) // 100)))
    if slot == 6 or l16 + f(0x2c) < cost(slot):
        lc = 3000 if slot == 6 else cost(slot)
        if l16 < 1:
            out.append((0x5044, None))
        else:
            n, left = 0, lc - f(0x2c)
            while left > 0:
                left -= l16; n += 1
            out.append((0x504b, max(n, 1)))
    else:
        out.append((0x5050, None if slot == 6 else _cdiv(f(0x2c) + l16, max(cost(slot), 1))))
    # defence
    lc = base_cost(mem)
    le = _ci(minerals(_ci(prod * f(0x52) // 100)))
    l16 = le + f(0x60); l8 = f(0x62)
    if le == 0:
        out.append((0x5044, None))
    elif l16 <= l8:
        out.append((0x5054, None))
    else:
        l16 = max(0, l16 - l8)
        la = g(0x7b10) - f(0x6a)
        if f(0x22) == 0 or la < 0:
            la = 0
        if l16 <= la:
            out.append((0x505a, None))
        else:
            l16 = max(0, l16 - la)
            if lc * 2 > l16:
                n, left = 1, lc - l16
                while left > 0:
                    left -= le; n += 1
                out.append((0x504b, n))
            else:
                out.append((0x5061, _cdiv(l16, lc)))
    # industry
    lc = g(0x7b98)
    l16 = _ci(minerals(_ci(prod * f(0x54) // 100)))
    workers = f(0x3a) - f(0x6c)
    if l16 <= 0:
        out.append((0x5044, None))
    else:
        l20 = _cdiv(l16 * 10, lc)
        if f(0x3e) + _cdiv(l20, 10) > workers * f(0xae):
            if f(0xae) < g(0x7b94):
                out.append((0x5064, None) if race != 8 else ("tenths", l20))
            else:
                out.append((0x5016, None) if f(0x3e) < f(0x1e) * g(0x7b94) else (0x506a, None))
        else:
            out.append(("tenths", l20))
    # ecology
    l10 = _ci(prod * f(0x56) // 100)
    l20 = min(f(0x3e), workers * g(0x7b94))
    l22 = _cdiv(l20 * g(0x7b9a), 10)
    l12 = 0 if race == 2 else _cdiv(f(0x34) + l22, g(0x7b7c))
    if l10 < l12 or l10 == 0:
        out.append((0x5071 if l10 < l12 else 0x5044, None))
    else:
        eco = None
        if race != 2:
            l10 = max(0, l10 - l12)
            for flag, kinds, need, word in ((0x7b84, (0,), 200, 0x5077), (0x7b86, (1,), 150, 0x507d), (0x7b82, (1, 2), 300, 0x4f2e)):
                if l10 > 0 and g(flag) != 0 and f(0x26) in kinds:
                    l10 -= need - f(0x2a)
                    if l10 < 0:
                        eco = (word, None)
        if l10 > 0:
            l12 = 0 if f(0x1e) >= 300 else (g(0x7b7e) - f(0x1e) + f(0x1c)) * g(0x7b80)
            if l10 < l12:
                eco = (0x5082, None)
            else:
                tform = l12 > 0
                l10 -= l12
                l14 = growth(mem, c, f(0x1e)) + f(0x70)
                cap = (f(0x1e) - workers) * 10
                if _cdiv(l14, 10) + workers > f(0x1e):
                    l14 = cap
                l18 = l14 + boost(mem, c, l10)
                if _cdiv(l18, 10) + workers > f(0x1e):
                    l18 = cap
                d = _cdiv(l18, 10) - _cdiv(l14, 10)
                if d <= 0:
                    eco = (0x5082 if tform else 0x5089, None)
                else:
                    eco = (0x508f, d)
        elif eco is None and race != 2:
            eco = (0x5089, None)
        out.append(eco or (0x5044, None))
    # technology
    t = _cdiv(prod * f(0x58), 100)
    if race == 4:
        t += _cdiv(t, 2)
    if f(0x28) == 3:
        t *= 2
    if f(0x28) == 6:
        t *= 4
    if t < 0:
        t = 32767
    out.append(("rp", t))
    return prod, f(0x42), f(0x3a), f(0x5e), out

def growth(mem, c, q):
    """sm2_f0b41: natural growth in tenths of a population unit."""
    r = mem.farptr(PL) + c * PL_SZ
    f = lambda o: mem.s(r + o)
    owner = f(0x36)
    race = mem.dg(0x786e + 0xdd4 * owner)
    if q == 0:
        return 0
    if race == 2:
        v = _cdiv(100 - _cdiv(f(0x3a) * 100, q), 2)
    else:
        v = 100 - _cdiv((f(0x3a) + f(0x34)) * 100, q)
        k = f(0x26)
        if k == 0:
            v = _cdiv(v, 2) if v >= 0 else v * 2
        elif k == 2:
            v = v + _cdiv(v, 2) if v >= 0 else _cdiv(v * 2, 3)
        elif k == 3:
            v = v * 2 if v >= 0 else _cdiv(v, 2)
        if race == 3:
            v += v
    res = _cdiv(f(0x3a) * v + 5, 100) + f(0x70)
    if v > 0 and res < 1:
        res = 1
    if f(0x3a) + _cdiv(res, 10) < 1:
        res = 1
    return res

def boost(mem, c, bc):
    """sm2_f0cf9: extra growth (tenths) that BC of ecology spending buys."""
    r = mem.farptr(PL) + c * PL_SZ
    owner = mem.s(r + 0x36)
    race = mem.dg(0x786e + 0xdd4 * owner)
    v = _cdiv(bc * 10, max(1, mem.dg(0x7b88 + 0xdd4 * owner)))
    if race == 3:
        v += v
    if race == 2:
        v = _cdiv(v, 2)
    return min(v, _cdiv(mem.s(r + 0x3a) * 10, 4))

PANEL_WORDS = {0x5044: "nothing", 0x504b: "years to finish", 0x5050: "this turn", 0x5054: "upgrading bases",
               0x505a: "building the shield", 0x5061: "per year", 0x5064: "refitting factories",
               0x5016: "factories at maximum", 0x506a: "into the reserve", 0x5071: "waste not cleaned",
               0x5077: "atmosphere terraform", 0x507d: "soil enrichment", 0x4f2e: "gaia transformation",
               0x5082: "terraforming", 0x5089: "clean", 0x508f: "more population"}

def colony_panel_text(mem, c):
    try:
        prod, tot, pop, bases, res = colony_panel(mem, c)
    except Exception as e:      # a port error must not stop play
        return ["Colony panel figures could not be worked out (%s)." % type(e).__name__]
    d = mem.ds * 16
    def gw(o):
        return gt_cstr(mem, d + o, 12).decode("ascii", "replace")
    ours, words = [], []
    for name, (code, n) in zip(("ships", "defence", "industry", "ecology", "technology"), res):
        if code == "tenths":
            ours.append("%s %d.%d factories per year" % (name, n // 10, n % 10)); words.append("%d.%d%s" % (n // 10, n % 10, gw(0x5061)))
        elif code == "rp":
            ours.append("%s %d research points" % (name, n)); words.append("%d RP" % n)
        elif code == 0x504b:
            ours.append("%s %d year%s to finish" % (name, n, "" if n == 1 else "s")); words.append("%d%s" % (n, gw(0x504b)))
        elif code == 0x5061:
            ours.append("%s %d bases per year" % (name, n)); words.append("%d%s" % (n, gw(0x5061)))
        elif code == 0x508f:
            ours.append("%s +%d population a year" % (name, n)); words.append("%s%d %s" % (gw(0x501a), n, gw(0x508f)))
        elif code == 0x5050:
            ours.append("%s ready this turn%s" % (name, "" if n is None else " (%d ships)" % n)); words.append(gw(0x5050))
        else:
            ours.append("%s %s" % (name, PANEL_WORDS.get(code, "?"))); words.append(gw(code))
    L = ["Colony panel for star %d: population %d, bases %d, production %d (%d in brackets)." % (c, pop, bases, prod, tot),
         "  Result beside each spending bar: " + "; ".join(ours) + "."]
    dz = mem.farptr(0xcb66); slot = mem.s(mem.farptr(PL) + c * PL_SZ + 0x5a)
    L.append("  Building: %s." % ("a star gate" if slot == 6 else "design %d, %s" % (slot + 1,
             mem.m[dz + 0x44 * slot: dz + 0x44 * slot + 12].split(b"\0")[0].decode("latin-1"))))
    L += [GT_HEAD] + gt_lines([starmap_panel_gt(mem, c), "Panel words: " + " | ".join(words)])
    return L

def planets_list_text(mem):
    """The planets list's rows and footer, as smov9_f0477 draws them (from the game's code, checked against
    a screenshot). Numbers in our words; star names, shield marks and notes words as game text."""
    d = mem.ds * 16
    S = lambda o: gt_cstr(mem, d + o, 24).decode("ascii", "replace")
    P = lambda t, k: gt_cstr(mem, d + mem.w(d + t + 2 * k), 24).decode("ascii", "replace")
    top, cnt = mem.dg(0xd20c), mem.dg(0xd210)
    ev = mem.farptr(0x778c)
    e = lambda o: mem.s(ev + o)
    dz = mem.farptr(0xcb66)
    L = ["Planets list rows %d to %d of %d (# star: population, change, factories, shield, bases, waste, production, space dock):"
         % (top + 1, min(cnt, top + 12), cnt)]
    gt = []
    for k in range(12):
        if k + top >= cnt:
            break
        st = mem.dg(0xe20c + 2 * (k + top))
        if not 0 <= st < 108:
            continue
        r = mem.farptr(PL) + st * PL_SZ
        f = lambda o: mem.s(r + o)
        ch = f(0x3a) - f(0x3c)
        prod = 0 if f(0xb4) == 3 else f(0x42)
        dock = ""
        if f(0x50) != 0:
            dock = "star gate" if f(0x5a) == 6 else mem.m[dz + 0x44 * f(0x5a): dz + 0x44 * f(0x5a) + 12].split(b"\0")[0].decode("latin-1")
        L.append("  %d star %d: population %d%s, factories %d, shield level %d, bases %d, waste %s, production %d%s"
                 % (k + top + 1, st, f(0x3a), (" (%+d)" % ch) if ch else "", f(0x3e), f(0x68), f(0x5e),
                    f(0x34) if f(0x34) else "-", prod, (", space dock: " + dock) if dock else ""))
        if e(0x2c) and e(0x30) == st: note = S(0x3ce0)
        elif e(0x3a) and e(0x3e) == st: note = S(0x3ce7)
        elif e(0x56) and e(0x5a) == st: note = S(0x3cf2)
        elif e(0x62) and e(0x66) == st: note = S(0x3cf8)
        elif f(0xb4) == 3: note = S(0x3d00)
        elif f(0xb4) == 1: note = S(0x3d0a)
        elif e(0x44) and e(0x48) == st: note = S(0x3d11)
        else:
            note = P(0x4cd6, f(0x28)) if f(0x28) != 2 else P(0x4ce4, f(0x26))
            if f(0x64) != 0:
                if note[:1] == " ": note = S(0x3d1a)
                elif note: note += S(0x3d24)
                else: note = S(0x3d25)
        sh = P(0x20a, f(0x68)).strip() if 0 <= f(0x68) < 8 else ""
        gt.append("%d %s%s%s" % (k + top + 1, star_name(mem, st), (" shield " + sh) if sh else "", (" notes: " + note.strip()) if note.strip() else ""))
    inc = mem.w(d + 0x7b66) + 65536 * mem.w(d + 0x7b68)
    def pct(n):
        if inc == 0: return "0%"
        v = n * 1000 // inc
        return ("0.%d%%" % v) if v < 10 else "%d.%d%%" % (v // 10, v % 10)
    spy = sum(mem.dg(0x7b12 + 2 * k) for k in range(1, max(1, min(mem.dg(0xcb8a), 6))))
    sec = mem.dg(0x7b42)
    L.append("Spending costs: ships %s, bases %s, spying %d.%d%%, security %d.%d%%. Total income: trade %d BC, planets %d BC."
             % (pct(mem.dg(0x7b52)), pct(mem.dg(0x7b54)), spy // 10, spy % 10, sec // 10, sec % 10, mem.dg(0x7b50), inc))
    L.append("Reserve transfer: +%d BC a turn from the slider; reserve %d BC."
             % (mem.dg(0x7b6e) * inc // 2000, struct.unpack_from("<i", mem.m, d + 0x7b6a)[0]))
    return L + [GT_HEAD] + gt_lines(gt)

def screen_extra(name, mem, g):
    L = []
    if name == "ship design":
        L += design_text(mem, g)
    if name.startswith("ship design: "):
        L += picker_text(mem, g)
    if name.startswith("scrap a design") or name.startswith("ship designs list") or name == "all six design slots are full":
        L += own_designs_text(mem, "Your ship designs (%d of 6 slots):" % mem.dg(0x7c0e))
        if name == "scrap a design: confirm":
            k = mem.dg(0xd4cc); ds = own_designs(mem)
            if 0 <= k < len(ds):
                L.append("Design chosen to scrap: %d, %s, %d in service. Scrapping removes those ships; a quarter of "
                         "their cost goes to the planetary reserve (%d BC)." % (k + 1, ds[k]["name"], ds[k]["ships"],
                         ds[k]["cost"] * ds[k]["ships"] // 4))
    if name == "send ships":
        src = mem.dg(0x74c6); dst = g["sel"]
        n = max(0, min(mem.dg(0xd4dc), 6))
        designs = [mem.dg(0xd4de + 2 * k) for k in range(n)]
        L.append("Sending from star %d to star %d (destination within reach: %s)." % (
            src, dst, {1: "yes", 2: "only with extended range"}.get(g["stars"][dst]["inrange"], "no") if 0 <= dst < len(g["stars"]) else "?"))
        for d in designs:
            have = mem.w(mem.ds * 16 + 0x7c1c + (src * 12 + d) * 2)
            L.append("  design %d: %d chosen of %d in orbit" % (d + 1, mem.dg(0xd4f8 + 2 * d), have))
        L += send_eta_text(mem, src, dst)
    if name == "fleet list":
        rows = fleetlist_rows(mem); top = mem.dg(0x43e0)
        if rows:
            L.append("Fleet list, rows %d to %d of %d (the screen shows five at a time; ships by design slot 1..6):"
                     % (top + 1, min(top + 5, len(rows)), len(rows)))
        else:
            L.append("Fleet list: you have no ships in orbit or in flight.")
        for k, (tr, star, fl) in enumerate(rows):
            if tr:
                r = mem.farptr(FL) + fl * FL_SZ
                cnt = [mem.s(r + 0xa + 2 * d) for d in range(6)]
                L.append("  row %d: fleet %d in flight to star %d: %s" % (k + 1, fl, star, "/".join(map(str, cnt))))
            else:
                cnt = [mem.w(mem.ds * 16 + 0x7c1c + (star * 12 + d) * 2) for d in range(6)]
                L.append("  row %d: in orbit at star %d: %s" % (k + 1, star, "/".join(map(str, cnt))))
        # smov12_f125b draws DG 0x7b52 as the upkeep figure (from the game's code; checked against a screenshot)
        L.append("Ship maintenance cost: %d BC a year." % mem.dg(0x7b52))
        L.append("Column headings are your design names: " + ", ".join(
            "%d %s" % (k + 1, mem.m[mem.farptr(0xcb66) + 0x44 * k: mem.farptr(0xcb66) + 0x44 * k + 12].split(b"\0")[0].decode("latin-1"))
            for k in range(max(0, min(mem.dg(0x7c0e), 6)))) + ".")
    if name == "galaxy overview":
        L += galaxy_text(mem, g)
    if name == "choose next research project":
        L += newresearch_text(mem)
    if name == "new technology message":
        L += newtech_text(mem)
    if name == "new technology question":
        L += techask_text(mem)
    if name == "galaxy status report":
        L += news_text(mem, g)
    if name == "planet close-up":
        L += closeup_text(mem, g)
    if name == "ship relocation":
        src = mem.dg(0x74c6); pl = mem.farptr(PL)
        L.append("New ships from your colony at star %d gather at star %d (chosen now: star %d)."
                 % (src, mem.s(pl + src * PL_SZ + 0x5c), g["sel"]))
    if name == "troop transports":
        src = mem.dg(0x74c6); pl = mem.farptr(PL)
        L.append("Troops from your colony at star %d (population %d; at most half can go). Chosen destination: %s; amount now %d."
                 % (src, mem.s(pl + src * PL_SZ + 0x3a), ("star %d" % g["sel"]) if mem.dg(0xdd42) else "none yet", mem.dg(0xdd40)))
        L.append("Order on record (live while this screen is open): %d troops to star %d." % (mem.s(pl + src * PL_SZ + 0x6c), mem.s(pl + src * PL_SZ + 0x6e)))
        L += transport_panel_words(mem, g, src)
    if name == "transport in flight":
        L += transport_panel_text(mem, g)
    if name == "rival ships in orbit":
        e = mem.dg(0x74d6); st = g["sel"]
        er = mem.ds * 16 + EMP + e * 0xdd4
        nd = max(0, min(mem.s(er + 0x3a0), 6))
        ships = [(d + 1, mem.w(er + 0x3ae + (st * 12 + d) * 2)) for d in range(nd)]
        L.append("Empire %d's ships in orbit at star %d, by design slot (the panel shows each design's picture, name and count): %s"
                 % (e, st, ", ".join("design %d: %d" % x for x in ships if x[1]) or "none"))
        L += rival_design_names(mem, e, [d for d, c in ships if c])
    if name == "High Council":
        L += council_text(mem, g)
    if name == "ground combat":
        L += ground_text(mem, g)
    if name == "audience":
        M = list_menu_text(mem)
        L += M if M else diplo_text(mem, g)[:1]
        L.append("  Escape backs out of a sub-menu; from the first menu or a message it leaves the audience." if M else "  Escape leaves the audience. The portrait is not described; the race is named in the names block below.")
    if name == "diplomat message":
        L += diplo_text(mem, g)
    if name == "race report":
        L += report_text(mem, g)
    if name == "status page":
        L += status_text(mem, g)
    if name == "new-game pick list":
        L += pick_text(mem, fields(mem))
    if name == "new-game settings":
        L += setup_text(mem, fields(mem))
    if name == "races screen":
        L += races_text(mem, g)
    if name == "spies caught":
        rows = spies_rows(mem)
        L.append("Spies caught, for each empire you have met (your count, their count):")
        for j, a, b in rows:
            L.append("  empire %d: %d, %d" % (j, a, b))
        if not rows:
            L.append("  (no empires listed)")
    if name == "redirect fleet":
        k = mem.dg(0x74d8)
        mode = mem.dg(0xd4b2)
        fr = mem.farptr(FL) + k * FL_SZ
        own = mem.s(fr)
        if own != 0:
            er = mem.ds * 16 + EMP + own * 0xdd4
            nd = max(0, min(mem.s(er + 0x3a0), 6))
            cnt = [(dd + 1, mem.w(fr + 0xa + 2 * dd)) for dd in range(nd)]
            L.append("Empire %d's fleet in flight, ships by design slot (the panel shows each design's picture, name and count): %s."
                     % (own, ", ".join("design %d: %d" % x for x in cnt if x[1]) or "none"))
            L += rival_design_names(mem, own, [d for d, c in cnt if c])
            L.append("The panel shows no destination or arrival time for a rival fleet; only the map hot areas work here.")
        elif mode == 0:
            L.append("Fleet %d is between stars and cannot be redirected in flight yet; this screen only shows it." % k)
        else:
            L.append("Redirecting fleet %d; chosen destination star %d." % (k, g["sel"]))
            dst = g["sel"]; pl = mem.farptr(PL)
            if 0 <= dst < g["nstars"]:
                f94 = mem.s(pl + PL_SZ * dst + 0x94)
                if mode != 0 and (f94 == 0 or (f94 == 2 and mem.dg(0xd4ca) == 0)):
                    L.append("The panel says the destination is out of ship range by %s parsecs."
                             % ((own_range_parsecs(mem, dst) or 0) - mem.dg(0x7b9c)))
                else:
                    e = travel_eta(mem, mem.s(fr + 8), mem.s(fr + 2), mem.s(fr + 4),
                                   mem.s(pl + PL_SZ * dst + 0xc), mem.s(pl + PL_SZ * dst + 0xe))
                    if e is not None:
                        L.append("Arrival: in %d turn%s (the panel's ETA)." % (e, "" if e == 1 else "s"))
    if name == "exploration report":
        st = mem.dg(0xccc0)
        L.append("Report on star %d." % st)
        s = g["stars"][st] if 0 <= st < len(g["stars"]) else None
        if s:
            L.append("What the report shows for it: %s." % planet_facts(s))
        if mem.dg(0xccb8) != 0:
            L.append("A colony ship of yours is here and can settle it (design %d)." % (mem.dg(0xccb6) + 1))
        L += exploration_text(mem, st)
    if name == "game menu":
        L.append("Sound setting: %s." % SOUND_WORDS.get(mem.dg(0x77e4), "unknown"))
    if name.startswith("copy check"):
        L.append("The game is asking a question answered from its printed manual. Answer it with the copy-check action and the choice number; the choice goes to a private file and is never logged.")
        L += copycheck_text(mem, fields(mem))
    if name == "space combat notice":
        L += combatnotice_text(mem)
    if name == "colony landing scene":
        L.append("A colony ship is landing at star %d." % mem.dg(0xcd36))
    if name == "space combat":
        c = combat_state(mem)
        cur = [s for s in c["stacks"] if s["i"] == c["cur"]]
        L.append("Space combat. Now moving: %s." % (look_text(cur[0]) if cur else "stack %d" % c["cur"]))
        L.append("On the grid (10 x 8 cells; only what the combat screen shows: ship counts and the pointer-over numbers):")
        for st in c["stacks"]:
            L.append("  " + look_text(st))
        legal = []
        for y in range(8):
            for x in range(10):
                if c["cell"](x, y) == -100:
                    legal.append("%d,%d" % (x, y))
        if legal:
            L.append("  cells blocked by obstacles: " + " ".join(legal))
        # missiles in flight are drawn on the grid (list at far 0xd150, count 0xd13c;
        # each entry: +4 shooter, +6 target (-1 = gone), +8/+0xa pixel x/y; from the game's code, runtime-checked)
        mb = mem.farptr(0xd150); ml = []
        for k in range(max(0, min(mem.dg(0xd13c), 30))):
            r = mb + k * 0x12
            tgt = mem.s(r + 6)
            if tgt < 0:
                continue
            who = lambda i: "planet" if i == 0 else ("stack %d" % i)
            ml.append("  missiles from %s heading for %s, now over cell %d,%d"
                      % (who(mem.s(r + 4)), who(tgt), mem.s(r + 8) // 32, mem.s(r + 0xa) // 24))
        if ml:
            L.append("Missiles in flight (drawn on the grid):")
            L += ml
    if name.startswith("ending scene"):
        L.append("The game is showing an ending scene: a timed picture sequence that a click or key skips.")
        if name.startswith("ending scene (seen when your empire has lost"):
            L.append("  This scene has no words: the game shows pictures only.")
        else:
            L.append("  Gap: the scene's own words and the name it shows are not passed on; this text only says which scene it is.")
    if name == "bomb the enemy colony your ships orbit?":
        st = mem.dg(0xcce4); r = mem.farptr(PL) + st * PL_SZ
        tr = mem.farptr(TR); troops = 0
        for k in range(max(0, min(g["ntrans"], 100))):
            if mem.s(tr + k * TR_SZ) == 0 and mem.s(tr + k * TR_SZ + 6) == st:
                troops += mem.s(tr + k * TR_SZ + 8)
        L.append("Your ships are in orbit of empire %d's colony at star %d: population %d, factories %d (as the page shows)."
                 % (mem.s(r + 0x36), st, mem.s(r + 0x3a), mem.s(r + 0x3e)))
        if troops:
            L.append("  The page also notes your troops heading there: %d." % troops)
        L.append("  The page does not say how much bombing would destroy.")
    if name == "spies succeeded: choose what to steal":
        e = mem.dg(0xd51e)
        L.append("Your spies got into empire %d (the page names its race and shows a picture). Pick a field to take "
                 "a technology from it; the page names only the fields, not the technologies." % e)
    if name == "spies can sabotage: choose a target":
        L += sabotage_target_text(mem, g)
    if name == "sabotage result":
        L += sabotage_result_text(mem, g)
    if name == "rival spies stole a technology":
        L += theft_text(mem, g)
    if name == "scrap missile bases (how many)":
        # the dialog draws the share bar and the count share * bases / 100 (from the game's code)
        pct = mem.dg(0xdd64); k = mem.dg(0xcc80)
        n = pct * mem.s(mem.farptr(PL) + k * PL_SZ + 0x5e) // 100
        L.append("Scrap missile bases at your colony, star %d: share chosen %d%%, bases to scrap as the dialog shows: %d." % (k, pct, n))
        L.append("  The dialog shows no refund amount; scrapping returns part of the bases' cost to the reserve (from the game's code).")
    if name == "orbital bombardment report":
        # runtime-checked: the game sets star, owner, population and factories lost
        # before calling this screen (from the game's code); values matched the screen at runtime
        own = mem.dg(0xccce)
        L.append("Orbital bombardment of star %d (%s): population lost %d, factories destroyed %d."
                 % (mem.dg(0xcce4), "your colony" if own == 0 else "empire %d's colony" % own, mem.dg(0xcce2), mem.dg(0xcce0)))
        # Note 26 asked for the attacker: sm5_f074e names only the colony's owner. The report is shown
        # only when you are the owner or the attacker (sm5_f0003, from the game's code), so the attacker is you
        # when the colony is not yours; on your own colony the game keeps the attacker in a register.
        L.append("  The page names only the colony's owner, not the attacker. %s"
                 % ("Your colony was bombed by an empire with warships at this star (the page does not say which)."
                    if own == 0 else "The bombing was yours."))
        d = mem.ds * 16
        def ds(o):   # keeps the strings' own edge spaces ("Your", " Colony", " FACTORIES")
            return "".join(chr(c) if 32 <= c < 127 else " " for c in gt_cstr(mem, d + o, 40))
        pop, fac = mem.dg(0xcce2), mem.dg(0xcce0)
        words = [ds(0x75a) + " " + ds(0x762),
                 (ds(0x76e) if own == 0 else race_name(mem, own)) + ds(0x6fd)]
        if mem.s(mem.farptr(PL) + mem.dg(0xcce4) * PL_SZ + 0x36) == -1:
            words.append(ds(0x773) + " " + ds(0x77a))
        elif pop == 0 and fac == 0:
            words.append(ds(0x784) + " " + ds(0x78c))
        else:
            if pop:
                words.append(str(pop) + ds(0x798) + " " + ds(0x7a1))
            if fac:
                words.append(str(fac) + (ds(0x7a8) if fac == 1 else ds(0x7b1)) + " " + ds(0x7bc))
        L += [GT_HEAD] + gt_lines([" / ".join(re.sub(" +", " ", w).strip() for w in words if w.strip())])
    if name == "your fleet was lost: cut off from supply":
        L.append("Your ships orbiting star %d were out of supply range of your colonies and are gone." % mem.dg(0xcc80))
        L += [GT_HEAD] + gt_lines([gt_clean(gt_cstr(mem, mem.ds * 16 + 0xdf24, 160))])
    if name == "new ships report":
        ev = mem.farptr(0x778c)
        n = mem.dg(0x7c0e)
        L.append("Ships finished this turn, by design: %s (shown for star %d)."
                 % ("/".join(str(mem.s(ev + 0x1a4 + 2 * k)) for k in range(max(0, min(n, 6)))), g["sel"]))
    if name == "research":
        L += research_text(mem)
    if name == "planets list":
        L.append("Planets-list slider value %d." % mem.dg(0x7b6e))
        L += planets_list_text(mem)
    return L

def star_shown_name(mem, n):
    """A star's name where the game shows it: on the map for a star with a known owner (seen owner,
    DG far 0x772e), and in the planet panel for an explored star (+0x7c). Runtime-checked against
    two map pictures (explored stars with no owner carry no name on the map). Else ""."""
    if not 0 <= n < min(mem.dg(0xcb86), 108):
        return ""
    if mem.s(mem.farptr(PL) + PL_SZ * n + 0x7c) == 0 and mem.s(mem.farptr(0x772e) + 2 * n) == -1:
        return ""
    return star_name(mem, n)

def names_block(mem, out, acts):
    """Gap fix: the screens name races and stars where this text uses numbers. Every
    'empire N' and 'star N' that this screen's text mentions is named here, as game text: race names
    of every empire in the game show in the galaxy map key, and star names show on the map and the
    planet panel (star_shown_name). Never logged (game text); MOO_NO_GAMETEXT=1 leaves it out."""
    if GT_OFF:
        return []
    txt = "\n".join(l for l in out if not l.startswith(GT_MARK)) + "\n" + "\n".join(a["label"] for a in acts)
    es = sorted({int(x) for x in re.findall(r"\bempires? (\d)\b", txt)} | {int(x) for x in re.findall(r"\bempire (\d) or empire", txt)})
    ne = mem.dg(0xcb8a)
    es = [e for e in es if 0 <= e < ne]
    ss = sorted({int(x) for x in re.findall(r"\bstars? (\d{1,3})\b", txt)})
    ss = [(n, star_shown_name(mem, n)) for n in ss]
    ss = [(n, nm) for n, nm in ss if nm]
    texts = []
    if es:
        texts.append("Races: " + "; ".join("empire %d = %s%s" % (e, race_name(mem, e) or "?", " (you)" if e == 0 else "") for e in es) + ".")
    if ss:
        texts.append("Star names: " + "; ".join("%d = %s" % (n, nm) for n, nm in ss) + ".")
    if not texts:
        return []
    return ["Names the screen shows (" + GT_HEAD[len("Game text on this screen ("):]] + gt_lines(texts)

def home_name_length(mem):
    """How many characters of your home world's name the game kept: the name of the star you own at the start
    (the start-up program copies the typed name into that star's record), or None if it cannot be told."""
    if mem.prog != 0:
        return None
    try:
        base = mem.farptr(PL)
        own = [k for k in range(108) if mem.s(base + k * PL_SZ + 0x36) == 0]
    except Exception:
        return None
    if len(own) != 1:
        return None
    r = base + own[0] * PL_SZ
    n = 0
    while n < 12 and mem.b(r + n):
        n += 1
    return n

def render(mem, save=True):
    g = game(mem)
    if mem.prog == 1:
        g["turn"] = "-"     # start-up program: there is no turn yet
    if mem.state == 4 and mem.prog == 1:
        # the start-up program's new-game names (the start-up program's name editor). The two prompts
        # differ in the editor's box width argument (from the game's code: 0x41 first prompt, 0x32 second).
        ident = identify(mem, mem.rcs, mem.rip)
        wid = mem.w(mem.ss * 16 + mem.sp + 8)
        which = {0x41: "your leader name", 0x32: "your home world name"}.get(wid, "a name (unrecognised prompt)")
        out = ["== new game: type %s (text entry; the offered text is not passed on) ==" % which,
               "   caller: %s+0x%x %s" % (ident[0], ident[1], ident[2] or "")]
        n = min(11, mem.w(mem.ss * 16 + mem.sp + 12))
        if wid == 0x32:
            # the editor stops at n characters and also at the box's width (0x32 = 50 pixels for this prompt,
            # from the game's code), so how many letters fit depends on the letters: runtime-checked, 11 narrow
            # letters (i) were all kept, 10 of 11 R's, 7 of 8 M's and 7 of 11 W's
            out.append("Type a name of 1 to %d letters, digits, spaces, '-' or '.'. The game keeps only as much as "
                       "fits its box, which is narrow: wide letters such as M or W take more room, so a name of more "
                       "than about 7 letters may be cut, and the next screen says if it was. The game asks again "
                       "while the name is empty." % n)
        else:
            out.append("Type a name of 1 to %d letters, digits, spaces, '-' or '.'. The game asks again while the "
                       "name is empty." % n)
        acts = [A("type %s" % which, "TEXT {t}", "text"), A("press Escape (keep what the box holds)", "ESC")]
        name = "new game: " + which
    elif mem.state == 4:
        ident = identify(mem, mem.rcs, mem.rip)
        out = ["== name the new colony (text entry) ==",
               "   caller: %s+0x%x %s" % (ident[0], ident[1], ident[2] or "")]
        out += snapshot_text(g, "text", mem)
        out.append("New colony at star %d. Type a name of 1 to 11 letters, digits, spaces, '-' or '.'; "
                   "the game also cuts a name that is too wide to fit its box." % mem.dg(0xcd36))
        # smov19_f05a1 copies the star's name into DG 0xde24 and edits it there in the
        # box at 0x7d,0x61 (from the game's code); the box shows it, so it is shown here as game text
        out += ["The box offers a name (Escape keeps it):"] + [GT_HEAD] + gt_lines(
            [gt_clean(gt_cstr(mem, mem.ds * 16 + 0xde24, 16))])
        acts = [A("type a name for it", "TEXT {t}", "text"), A("keep the name the game offers", "ESC")]
        name = "name the new colony"
    elif mem.state == 2:
        ident = identify(mem, mem.rcs, mem.rip)
        if ident[2] == "sm46_f000a" or (ident[0], ident[1]) == ("sm46", 0x36c):
            # this is the game's help page (its notes to the player); its words are shown
            out = ["== The game's notes page is up (help page; any key goes on) ==",
                   "   caller: %s+0x%x %s" % (ident[0], ident[1], ident[2] or "")]
            out += snapshot_text(g, "anykey", mem)
            out += help_text(mem)
        else:
            out = ["== A message is up that waits for any key (shown by the game; this caller is not read yet) ==",
                   "   caller: %s+0x%x %s" % (ident[0], ident[1], ident[2] or "")]
            out += snapshot_text(g, "anykey", mem)
        name = "any-key message"
        if mem.prog != 1 and mem.dg(0xd156) != 1 and ident[0] == "?" and ident[1] == 0x4634:
            out[0] = "== combat planet panel (press a key to go back to the combat) =="
            out += combat_planet_text(mem)
            name = "combat planet panel"
        if mem.prog != 1 and mem.dg(0xd156) == 1:
            out[0] = "== combat scan (press a key to go back to the combat) =="
            out += combat_scan_text(mem)
            name = "combat scan"
        acts = [A("continue (press a key)", "CONT")]
    else:
        fr = frames(mem)
        idents = [f[1] for f in fr]
        name, fn, who = None, None, None
        for ident in idents:
            if ident[2] in SCREENS:
                name, fn = SCREENS[ident[2]]; who = ident
                break
        F = fields(mem)
        if fn is None and is_mainmenu(mem, F):
            name, fn, who = "main menu", screen_mainmenu, ("ORION", 0, "main menu")
        if fn is None and is_orion_load(mem, F):
            name, fn, who = "load game slots (start-up)", screen_orionload, ("ORION", 0, "load screen")
        if fn is None:
            name, fn, who = "unrecognised screen", screen_unknown, idents[0] if idents else ("?", 0, None)
        acts = fn(mem, F, g)
        # deny-list guard: never offer an answer to a hidden typed word (kind 8), a text
        # field by number (kind 4), a disabled list row, or a keyboard-only field with no
        # on-screen box. The hook (v4) refuses these too; this keeps them off the list.
        kept = []
        for x in acts:
            mm = re.match(r"(ANS|SLIDER|GRID) (\d+)", x["cmd"])
            f = F.get(int(mm.group(2))) if mm else None
            if f is not None and (f["kind"] in (4, 8) or (not f["boxed"] and not x.get("kb")) or (f["kind"] == 10 and not f["en"])):
                slog("  withheld from the action list: %s (field %d, kind %d)" % (x["label"], f["i"], f["kind"]))
                continue
            kept.append(x)
        acts = kept
        if not any(x["cmd"] == "ESC" for x in acts) and fn is not screen_copycheck:
            if name == "space combat" and any(x["label"].startswith("done: end this stack") for x in acts):
                # the input poll returns -1 for Escape and for a right click
                # (the shared input routine); the combat loop (smov5_f0473) treats -1 like Done (from the game's code)
                acts.append(A("escape (same as a right click): ends this stack's turn, like done", "ESC"))
            else:
                acts.append(A("escape (back out)", "ESC"))
        shown = name
        if name == "redirect fleet" and mem.s(mem.farptr(FL) + mem.dg(0x74d8) * FL_SZ) != 0:
            shown = "rival fleet in flight (look only)"   # same game screen, rival fleet
        out = ["== %s (%s+0x%x %s; wait called from %s+0x%x) ==" % (
            shown, who[0], who[1], who[2] or "", idents[0][0], idents[0][1])]
        if mem.prog != 1:   # no game snapshot on start-up screens (no game exists there yet)
            out += snapshot_text(g, name, mem)
        out += screen_extra(name, mem, g)
        out += slot_extra(name, mem)
        if name == "star map" and 0 <= g["sel"] < g["nstars"] and mem.s(mem.farptr(PL) + g["sel"] * PL_SZ + 0x36) == 0:
            out += colony_panel_text(mem, g["sel"])
        elif name == "star map" and 0 <= g["sel"] < g["nstars"]:
            out += ["The planet panel for the selected star:"] + other_panel_text(mem, g, g["sel"])
        if name == "star map" and mem.s(mem.farptr(0x778c) + 0x2f6) != 0:
            out.append("A notice about your colonies is up over the map (%d pending); dismiss it before ending the turn."
                       % mem.s(mem.farptr(0x778c) + 0x2f6))
            out += colony_notice_text(mem)
        if name == "unrecognised screen":
            out.append("This screen is outside the labelled set. If it is ship design, diplomacy or saving, "
                       "stop and report back instead of playing it.")
    if mem.prog != 1:
        out += names_block(mem, out, acts)
    out.append("Actions:")
    for k, a in enumerate(acts, 1):
        out.append("  %d. %s" % (k, a["label"]))
    if save:
        json.dump(dict(seq=mem.seq, screen=name, turn=g["turn"], acts=acts), open(STATE, "w"))
    return "\n".join(out)

# ---------------------------------------------------------------- hook I/O
def last_ready():
    seq = 0
    if os.path.exists(LOG):
        for line in open(LOG):
            p = line.split()
            if len(p) >= 2 and p[1] == "READY":
                seq = int(p[2].split("=")[1])
    return seq

def send(lines):
    with open(CMD, "a") as f:
        for l in lines:
            f.write(l + "\n")

def request_dump(timeout=180):
    before = last_ready()
    send(["DUMP"])
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(0.5)
        if last_ready() > before:
            time.sleep(0.2)
            return Mem(DUMP)
    raise SystemExit("no export within %d s (the game may be busy, or outside the wait)" % timeout)

def settled_dump(rounds=5):
    """Export, then export again while the game is still changing screens. Runtime-found (combat,
    runtime-checked): the first export after an answer can come before the computer side has finished its
    move, so the text would be out of date; a field-table change logged after the export means
    the snapshot must be taken again."""
    mem = request_dump()
    for _ in range(rounds):
        time.sleep(1.5)
        lines = open(LOG).read().splitlines()
        last = max([k for k, l in enumerate(lines) if " READY " in l] or [0])
        new = lines[last + 1:]
        if not any(" TABLE " in l or " ANYKEY " in l or " TEXTWAIT " in l or " EXEC " in l for l in new):
            break
        mem = request_dump()
    return mem

def slog(text):
    # anything in single quotes (labels that carry on-screen text) is withheld by construction
    text = re.sub(r"'[^'\n]*'", "'[text withheld]'", text)
    text = re.sub(r"(FIELDTEXT \d+ \d+ ).*?(;|$)", r"\1[typed name withheld]\2", text)
    with open(SLOG, "a") as f:
        f.write(time.strftime("%H:%M:%S ") + text + "\n")

def rejected_since(nlines):
    out = []
    lines = open(LOG).read().splitlines()
    for l in lines[nlines:]:
        if " REJECT " in l:
            out.append(l.split(" ", 1)[1])
    return out

def pending_confirm(mem, screen):
    """The unanswered replace-a-save question, if the game is still on the save slot
    list with the same slot chosen; otherwise the question has lapsed and is dropped."""
    if not os.path.exists(CONFIRMF):
        return None
    try:
        p = json.load(open(CONFIRMF))
    except ValueError:
        p = None
    if p and screen == "save game slots" and mem.dg(0xce28) == p["sel"]:
        return p
    os.remove(CONFIRMF)
    return None

def main(argv):
    if len(argv) < 2 or argv[1] not in ("show", "render", "do"):
        print(__doc__); return 2
    if not os.path.isdir(RUN):
        print("There is no run folder at %s, so nothing was done: start a game with moo start, or set MOO_RUN to "
              "the run folder that moo start made." % RUN)
        return 1
    if argv[1] == "render":
        print(render(Mem(DUMP))); return 0
    if argv[1] == "show":
        mem = request_dump()
        text = render(mem)
        # the replace-a-save question is this interface's own, so the game still shows
        # the slot list under it; while it is unanswered, show prints the question again (and its
        # actions stay live), so the numbers printed are always the ones "do" acts on.
        pend = pending_confirm(mem, json.load(open(STATE))["screen"])
        if pend:
            json.dump(dict(seq=mem.seq, screen="confirm overwrite", turn=pend["turn"], acts=pend["acts"]), open(STATE, "w"))
            text = "\n".join(pend["out"])
        print(text); return 0
    st = json.load(open(STATE))
    if os.path.exists(CONFIRMF):
        os.remove(CONFIRMF)   # any answer ends a pending replace-a-save question
    k = int(argv[2])
    if not 1 <= k <= len(st["acts"]):
        raise SystemExit("no such action")
    a = st["acts"][k - 1]
    cmd = a["cmd"]
    if a["need"] == "secret":
        # copy check: the choice goes only to a private one-line file that the hook reads once and
        # deletes; nothing that names the choice is written to cmd.txt, the session log or stdout.
        if len(argv) < 4: raise SystemExit("this action needs a choice number")
        mem = request_dump()
        F = fields(mem)
        ch = [f for f in sorted(F.values(), key=lambda f: f["i"]) if f["boxed"] and f["kind"] in (0, 5, 7)]
        k2 = int(argv[3])
        if not 1 <= k2 <= len(ch): raise SystemExit("no such choice")
        sp = os.environ.get("MOOHOOK_SECRET", SECRETF)
        fd = os.open(sp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.write(fd, ("ANS %d\n" % ch[k2 - 1]["i"]).encode()); os.close(fd)
        nlines = len(open(LOG).read().splitlines())
        send(["SECRET"])
        slog("turn %s, %s: copy check answered (withheld by construction)" % (st["turn"], st["screen"]))
        time.sleep(1.0)
        if os.path.exists(sp): os.remove(sp)
        mem = settled_dump()
        rej = rejected_since(nlines)
        text = render(mem)
        if rej: text = "The hook refused that answer: " + "; ".join(rej) + "\n" + text
        print(text); return 0
    if a["need"] == "value":
        if len(argv) < 4: raise SystemExit("this action needs a value")
        cmd = cmd.format(a=int(argv[3]))
    elif a["need"] == "text":
        if len(argv) < 4: raise SystemExit("this action needs a name")
        t = " ".join(argv[3:])
        if not re.fullmatch(r"[A-Za-z0-9.\-][A-Za-z0-9 .\-]{0,10}", t):
            raise SystemExit("a name is 1 to 11 letters, digits, spaces, '-' or '.', not starting with a space")
        cmd = cmd.format(t=t)
    elif a["need"] == "cell":
        if len(argv) < 5: raise SystemExit("this action needs a cell x y")
        cmd = cmd.format(a=int(argv[3]), b=int(argv[4]))
    if cmd.startswith("FIELDTEXT ") or cmd.startswith("FIELDKEEP "):
        # kind-4 text fields: the hook refuses a direct answer, so press the field naturally;
        # the game's own in-place editor then reads plain keys until Enter.
        if cmd.startswith("FIELDKEEP "):
            _, x, y = cmd.split(" "); keys = []; pre = []
        else:
            _, x, y, t = cmd.split(" ", 3); pre = ["KEY backspace"]
            keys = ["KEY " + {" ": "space", "-": "minus", ".": "period"}.get(c, c.lower()) for c in t]
        lines = ["CLICK %s %s" % (x, y), "SLEEP 400"] + pre + keys + ["KEY enter"]
        nlines = len(open(LOG).read().splitlines())
        send(lines)
        slog("turn %s, %s: %s -> %s" % (st["turn"], st["screen"], a["label"], "; ".join(lines)))
        time.sleep(1.0 + 0.1 * len(lines))
        mem = settled_dump()
        print(render(mem)); return 0
    if cmd.startswith("SAVEOK "):
        # Overwrite check: OK writes the chosen slot at once. If that slot already holds
        # a save, ask first; "no" sends nothing to the game.
        mem = request_dump()
        sel = mem.dg(0xce28)
        names = slot_names(mem)
        ans = "ANS " + cmd.split()[1]
        if 0 <= sel < 6 and names[sel][0]:
            path = os.path.join(RUN, "c", "SAVE%d.GAM" % (sel + 1))
            out = ["== confirm: replace a saved game? (asked by this interface; nothing sent yet) ==",
                   "Slot %d already holds a saved game named %r%s. Saving now replaces it, and the old save "
                   "cannot be got back from the game." % (sel + 1, names[sel][1],
                   " (its file is on disk)" if os.path.exists(path) else ""),
                   "Actions:", "  1. yes, replace slot %d" % (sel + 1), "  2. no, keep the old save (back to the slot list)"]
            acts = [A("yes, replace slot %d" % (sel + 1), ans), A("no, keep the old save (back to the slot list)", "KEEPSAVE")]
            json.dump(dict(seq=mem.seq, screen="confirm overwrite", turn=st["turn"], acts=acts), open(STATE, "w"))
            json.dump(dict(sel=sel, turn=st["turn"], acts=acts, out=out), open(CONFIRMF, "w"))
            slog("turn %s, %s: %s -> asked to confirm replacing slot %d (nothing sent)" % (st["turn"], st["screen"], a["label"], sel + 1))
            print("\n".join(out)); return 0
        cmd = ans
    if cmd == "KEEPSAVE":
        slog("turn %s, %s: %s (nothing sent)" % (st["turn"], st["screen"], a["label"]))
        print("Kept the old save; nothing was sent to the game.\n" + render(request_dump())); return 0
    if cmd.startswith("LOOK "):
        mem = settled_dump()   # fresh export (a DUMP is not an answer), so the look is never stale
        render(mem)
        k = int(cmd.split()[1])
        st = [x for x in combat_state(mem)["stacks"] if x["i"] == k]
        slog("turn %s, %s: %s (local query, nothing sent)" % (st and "?" or "?", "space combat", a["label"]))
        out = [look_text(st[0])] if st else ["no such stack"]
        if st:
            # the pointer-over line (smov5_f10f5) also draws the stack's name (the design
            # name, or the planet's name for stack 0) at the bottom left; shown as game text
            r = mem.ds * 16 + mem.dgu(CB_STK) + k * CB_SZ
            out += [GT_HEAD] + gt_lines([gt_clean(gt_cstr(mem, r + 4, 0x3e))])
        print("\n".join(out))
        return 0
    nlines = len(open(LOG).read().splitlines())
    send([cmd])
    slog("turn %s, %s: %s -> %s" % (st["turn"], st["screen"], a["label"], cmd))
    mem = settled_dump()
    rej = rejected_since(nlines)
    text = render(mem)
    if rej:
        text = "The hook refused that answer: " + "; ".join(rej) + "\n" + text
        slog("  refused: " + "; ".join(rej))
    if a["need"] == "text" and st["screen"] == "new game: your home world name" and mem.prog == 0:
        kept = home_name_length(mem)
        if kept is not None and kept < len(t):
            text = ("The game kept the first %d of the %d characters you typed for your home world name; the rest "
                    "did not fit its box.\n" % (kept, len(t))) + text
    print(text)
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv))
