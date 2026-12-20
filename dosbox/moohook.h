/* SPDX-License-Identifier: GPL-2.0-or-later
 *
 * moohook.h - a hook for DOSBox 0.74-3 that lets a text front end play the game through its
 * own shared input wait. Included once, from src/cpu/core_normal.cpp (see the patch beside it).
 * The game files and the game's code are not patched. The hook watches a few instruction
 * addresses (the input wait's decision point and common tail, the any-key wait's entry and
 * return, and the start-up program's standalone text editor) and, when told to, returns a
 * field answer through the wait's own tail.
 * The addresses fit one version of the game only; the launcher checks that version by hash
 * before it starts DOSBox.
 *
 * Environment:
 *   MOOHOOK_LOG   text log: field metadata, return codes, events (no game text)
 *   MOOHOOK_CMD   command file (append-only; one command per line)
 *   MOOHOOK_EXE   directory holding ORION.EXE and STARMAP.EXE (read only)
 *   MOOHOOK_SECRET one-line answer file for the game's copy check. Read once by the SECRET
 *                 command and deleted at once; its content is never logged.
 *   MOOHOOK_DUMP  memory export file, rewritten on each DUMP command. It is a raw copy of
 *                 conventional memory for the text front end, which applies its own
 *                 allowlist. It is never a log.
 *
 * Command file lines:
 *   ANS i          answer the next wait with field i
 *                  (kinds 0,1,2,3,5,7,9 and enabled 10; kind 3/9/10 values written as the game does)
 *   SLIDER i v     answer with slider field i (kind 6) set to v (clamped to its range)
 *   GRID i cx cy   answer with grid field i (kind 11) at cell cx,cy
 *   ESC            answer with -1 (Escape)
 *   NONE           answer with 0
 *   DUMP           at the next wait (or while an any-key wait is up) write the memory export
 *   CONT           while an any-key wait is up, press space (natural input)
 *   KEY name | CLICK x y [R] | MOVE x y | SLEEP ms | SHOT | MARK word | STATUS | QUIT
 *                  low-level input and housekeeping, for testing
 *   TEXT word      while the game's standalone text editor is up: type the word
 *                  with natural keys (one backspace, which clears the offered text, the
 *                  letters, then Enter). Letters, digits, space, '-' and '.' only, 1..11 chars.
 *   ESC            while that editor is up: press Escape (the editor keeps the offered text)
 * The text editor state also takes DUMP, and its return is logged as TEXT-DONE.
 *
 * Copy check, answers kept out of every log by construction: while the wait's caller is the
 * copy check (STARMAP overlay code at 0x2c17, recognised by its overlay bytes), the only
 * answer accepted is SECRET (read from MOOHOOK_SECRET, file deleted on read). ANS, ESC, NONE,
 * SLIDER, GRID, CLICK, KEY and MOVE are refused without echoing them, and the ANSWER and RET
 * lines say "withheld" instead of the field or return value, so no line of the hook's log holds the answer.
 *
 * Keyboard-only fields (no on-screen box) are refused unless on an explicit allowlist. Allowed:
 * on the star map, the two ordinary hotkey fields that set codes 22 and 23, recognised by their
 * hotkey byte against the game's own strings (DG 0x4f98, 0x4ee2) and only when exactly one
 * boxless kind-7 field carries that key (hidden typed words, kind 8, can share the first letter
 * and are always refused). Everything else stays denied.
 * Refused always: kind 8 (hidden typed words: the cheat deny list), kind 4 (text entry,
 * out of scope), disabled kind 10, and answers whose kind does not match the command.
 */
#ifndef MOOHOOK_H
#define MOOHOOK_H
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <string>
#include <vector>
#include <deque>
#include <sys/stat.h>
#include "keyboard.h"
#include "pic.h"
#include "mem.h"
#include "regs.h"

void Mouse_SetAbs320(int x, int y);
void Mouse_ButtonPressed(Bit8u button);
void Mouse_ButtonReleased(Bit8u button);
void MOOHOOK_Shot(void);

struct MooProg {
	const char *name;
	Bit16u segpara, hook_off, tail_off, dgpara;
	Bit16u cnt, tbl, sel, d10, mousemode, rclick;
	Bit16u hover_off, ptrx;
	Bit16u anykey_off;     /* entry of the any-key wait in the same segment (0 = not hooked) */
	Bit16u text_off;       /* entry of the standalone text editor in the same segment (0 = not hooked) */
};
static const MooProg moo_progs[2] = {
	{ "STARMAP.EXE", 0x2615, 0x5b78, 0x5b8b, 0x326b, 0xec68, 0xec6e, 0x6cf8, 0x6d10, 0x6cf6, 0x6d1a, 0x2184, 0x6374, 0x2285, 0x2a25 },
	{ "ORION.EXE",   0x135e, 0x5b82, 0x5b95, 0x1f0b, 0x9b60, 0x9b66, 0x2e9c, 0x2eb4, 0x2e9a, 0x2ebe, 0x218e, 0x2518, 0, 0x2a2f },
};

/* code spots recognised by the overlay bytes before the wait's return address */
struct MooSpot { int prog; long ovfo; Bit16u lo, hi; };
static const MooSpot SPOT_COPYCHECK = { 0, 453968L, 0x2c17, 0x2c17 + 797 };   /* the copy check */
static const MooSpot SPOT_STARMAP   = { 0, 474960L, 0x0000, 6341 };            /* the star map */

enum { ST_RUN = 0, ST_WAIT = 1, ST_ANYKEY = 2, ST_ANYKEY_CONT = 3, ST_TEXT = 4, ST_TEXT_TYPING = 5 };

static struct {
	bool init;
	FILE *log;
	std::string cmdpath, exedir, dumppath;
	long cmdpos;
	std::deque<std::string> q;
	int prog;
	Bit16u loadseg;
	PhysPt lin_hook, lin_tail, lin_hover, lin_anykey, lin_anyret, lin_text, lin_textret;
	bool hover_logged;
	Bit32u passes, lastsig; Bit16u lastcnt;
	double sleep_until;
	int release_pending;
	std::vector<unsigned char> exe[2];
	Bit32u tick, dumpseq, dumpsig;
	int stable, waitpasses;
	int state;
	/* context of the any-key wait */
	Bit16u ak_ss, ak_sp, ak_bp, ak_retip, ak_retcs;
	/* context of the text editor */
	Bit16u tx_ss, tx_sp, tx_bp, tx_retip, tx_retcs, tx_maxlen;
	std::deque<int> keyq;   /* pending natural keys: KBD_KEYS, | 0x1000 for shifted */
	std::string secretpath;
	bool secret, at_starmap; /* the wait's caller is the copy check / the star map */
} mh;

static void mh_log(const char *fmt, ...) {
	if (!mh.log) return;
	va_list ap; va_start(ap, fmt);
	fprintf(mh.log, "%.3f ", PIC_FullIndex() / 1000.0);
	vfprintf(mh.log, fmt, ap);
	fputc('\n', mh.log); fflush(mh.log);
	va_end(ap);
}

static void mh_loadexe(int i) {
	std::string p = mh.exedir + "/" + moo_progs[i].name;
	FILE *f = fopen(p.c_str(), "rb");
	if (!f) return;
	fseek(f, 0, SEEK_END); long n = ftell(f); fseek(f, 0, SEEK_SET);
	mh.exe[i].resize(n);
	if (fread(&mh.exe[i][0], 1, n, f) != (size_t)n) mh.exe[i].clear();
	fclose(f);
}

static long mh_callsite(PhysPt ret) {
	if (mh.prog < 0) return -1;
	std::vector<unsigned char> &e = mh.exe[mh.prog];
	const int W = 32, MAXMISS = 6;
	if (e.size() < (size_t)W) return -1;
	unsigned char b[W];
	for (int k = 0; k < W; k++) b[k] = mem_readb(ret - W + k);
	long best = -1; int bestmiss = MAXMISS + 1, ties = 0;
	for (size_t o = 0; o + W <= e.size(); o++) {
		int miss = 0;
		for (int k = W - 1; k >= 0 && miss <= bestmiss; k--) if (e[o + k] != b[k]) miss++;
		if (miss < bestmiss) { bestmiss = miss; best = (long)o + W; ties = 0; }
		else if (miss == bestmiss) ties++;
	}
	return (best >= 0 && ties == 0) ? best : -1;
}

static bool mh_inspot(const MooSpot &sp, Bit16u rcs, Bit16u rip) {
	if (mh.prog != sp.prog || rip < sp.lo || rip >= sp.hi || rip < 24) return false;
	std::vector<unsigned char> &e = mh.exe[mh.prog];
	if (e.size() < (size_t)(sp.ovfo + rip)) return false;
	PhysPt ret = ((PhysPt)rcs << 4) + rip;
	int miss = 0;
	for (int k = 1; k <= 24 && miss <= 6; k++) if (mem_readb(ret - k) != e[sp.ovfo + rip - k]) miss++;
	return miss <= 6;
}

static void mh_init(void);
void MOOHOOK_OnExec(const char *name, Bit16u loadseg) {
	if (!mh.init) mh_init();
	{ const char *b0 = strrchr(name, '\\'); mh_log("DOSEXEC %s%s", b0 ? b0 + 1 : name, loadseg ? "" : " (com: not hooked)"); }
	if (!loadseg) return;
	const char *base = strrchr(name, '\\');
	base = base ? base + 1 : name;
	const char *c = strrchr(base, ':'); if (c) base = c + 1;
	for (int i = 0; i < 2; i++) {
		if (strcasecmp(base, moo_progs[i].name) == 0) {
			const MooProg &p = moo_progs[i];
			mh.prog = i; mh.loadseg = loadseg;
			PhysPt sb = (PhysPt)(Bit16u)(loadseg + p.segpara) << 4;
			mh.lin_hook = sb + p.hook_off;
			mh.lin_tail = sb + p.tail_off;
			mh.lin_hover = sb + p.hover_off;
			mh.lin_anykey = p.anykey_off ? sb + p.anykey_off : 0xfffffffe;
			mh.lin_anyret = 0xfffffffd;
			mh.lin_text = p.text_off ? sb + p.text_off : 0xfffffffc;
			mh.lin_textret = 0xfffffffb;
			mh.lastsig = 0; mh.lastcnt = 0; mh.passes = 0; mh.state = ST_RUN; mh.dumpsig = 0; mh.secret = false; mh.at_starmap = false;
			if (mh.exe[i].empty()) mh_loadexe(i);
			mh_log("EXEC %s", p.name);
			return;
		}
	}
}

static void mh_readcmds(void) {
	FILE *f = fopen(mh.cmdpath.c_str(), "r");
	if (!f) return;
	fseek(f, mh.cmdpos, SEEK_SET);
	char line[256];
	while (fgets(line, sizeof line, f)) {
		size_t n = strlen(line);
		if (n == 0 || line[n - 1] != '\n') break;
		mh.cmdpos += (long)n;
		line[n - 1] = 0;
		if (line[0] && line[0] != '#') mh.q.push_back(line);
	}
	fclose(f);
}

static KBD_KEYS mh_key(const char *k) {
	static const struct { const char *n; KBD_KEYS v; } t[] = {
		{"esc",KBD_esc},{"enter",KBD_enter},{"space",KBD_space},{"tab",KBD_tab},
		{"f1",KBD_f1},{"up",KBD_up},{"down",KBD_down},{"left",KBD_left},{"right",KBD_right},
		{"plus",KBD_equals},{"minus",KBD_minus},{"backspace",KBD_backspace},{"period",KBD_period},
		{"1",KBD_1},{"2",KBD_2},{"3",KBD_3},{"4",KBD_4},{"5",KBD_5},{"6",KBD_6},{"7",KBD_7},{"8",KBD_8},{"9",KBD_9},{"0",KBD_0},
		{"a",KBD_a},{"b",KBD_b},{"c",KBD_c},{"d",KBD_d},{"e",KBD_e},{"f",KBD_f},{"g",KBD_g},{"h",KBD_h},{"i",KBD_i},
		{"j",KBD_j},{"k",KBD_k},{"l",KBD_l},{"m",KBD_m},{"n",KBD_n},{"o",KBD_o},{"p",KBD_p},{"q",KBD_q},{"r",KBD_r},
		{"s",KBD_s},{"t",KBD_t},{"u",KBD_u},{"v",KBD_v},{"w",KBD_w},{"x",KBD_x},{"y",KBD_y},{"z",KBD_z},
	};
	for (size_t i = 0; i < sizeof t / sizeof t[0]; i++) if (strcasecmp(k, t[i].n) == 0) return t[i].v;
	return KBD_NONE;
}

static int mh_charkey(char ch) {
	char b[2] = { 0, 0 };
	if (ch >= 'a' && ch <= 'z') { b[0] = ch; return mh_key(b); }
	if (ch >= 'A' && ch <= 'Z') { b[0] = (char)(ch - 'A' + 'a'); return mh_key(b) | 0x1000; }
	if (ch >= '0' && ch <= '9') { b[0] = ch; return mh_key(b); }
	if (ch == ' ') return KBD_space;
	if (ch == '-') return KBD_minus;
	if (ch == '.') return KBD_period;
	return -1;
}
static bool mh_starts(const std::string &s, const char *p) { return s.compare(0, strlen(p), p) == 0; }
/* commands that act at a wait (the tick leaves them queued) */
static bool mh_isanswer(const std::string &s) {
	return mh_starts(s, "ANS ") || mh_starts(s, "SLIDER ") || mh_starts(s, "GRID ") ||
		s == "ESC" || s == "NONE" || s == "DUMP" || s == "CONT" || mh_starts(s, "TEXT ") || s == "SECRET";
}

static void mh_w16(FILE *f, Bit16u v) { fputc(v & 0xff, f); fputc(v >> 8, f); }
static void mh_w32(FILE *f, Bit32u v) { mh_w16(f, v & 0xffff); mh_w16(f, v >> 16); }

/* Write the memory export. Header: "MHD2", seq, prog, state, loadseg,
 * ds, ss, sp, bp, ret_ip, ret_cs, callsite fileoff, then 0xA0000 bytes of memory. */
static void mh_dump(int state, Bit16u ss, Bit16u sp, Bit16u bp, Bit16u rip, Bit16u rcs) {
	if (mh.dumppath.empty()) { mh_log("DUMP refused: no MOOHOOK_DUMP"); return; }
	std::string tmp = mh.dumppath + ".tmp";
	FILE *f = fopen(tmp.c_str(), "wb");
	if (!f) { mh_log("DUMP failed: cannot write"); return; }
	mh.dumpseq++;
	long cs_off = mh_callsite(((PhysPt)rcs << 4) + rip);
	fwrite("MHD2", 1, 4, f);
	mh_w32(f, mh.dumpseq); mh_w16(f, (Bit16u)mh.prog); mh_w16(f, (Bit16u)state); mh_w16(f, mh.loadseg);
	mh_w16(f, (Bit16u)(mh.loadseg + moo_progs[mh.prog].dgpara)); mh_w16(f, ss); mh_w16(f, sp); mh_w16(f, bp);
	mh_w16(f, rip); mh_w16(f, rcs); mh_w32(f, (Bit32u)cs_off);
	for (int k = 0; k < 34; k++) fputc(0, f);   /* header padded to 64 bytes */
	static unsigned char buf[4096];
	for (PhysPt a = 0; a < 0xA0000; a += sizeof buf) {
		for (Bitu k = 0; k < sizeof buf; k++) buf[k] = mem_readb(a + k);
		fwrite(buf, 1, sizeof buf, f);
	}
	fclose(f);
	rename(tmp.c_str(), mh.dumppath.c_str());
	mh_log("READY seq=%u state=%s caller_fileoff=%ld", mh.dumpseq, state == ST_WAIT ? "wait" : state == ST_TEXT ? "text" : "anykey", cs_off);
}

static void mh_tick(Bitu) {
	PIC_AddEvent(mh_tick, 10.0f);
	mh.tick++;
	if (mh.release_pending > 0) {
		if ((mh.release_pending & 0xff) > 1) mh.release_pending--;
		else { Mouse_ButtonReleased((Bit8u)(mh.release_pending >> 8)); mh.release_pending = 0; }
		return;
	}
	if (PIC_FullIndex() < mh.sleep_until) return;
	if (!mh.keyq.empty()) {   /* natural keys for the text editor, one every 50 ms */
		int k = mh.keyq.front(); mh.keyq.pop_front();
		if (k & 0x1000) KEYBOARD_AddKey(KBD_leftshift, true);
		KEYBOARD_AddKey((KBD_KEYS)(k & 0xfff), true); KEYBOARD_AddKey((KBD_KEYS)(k & 0xfff), false);
		if (k & 0x1000) KEYBOARD_AddKey(KBD_leftshift, false);
		mh.sleep_until = PIC_FullIndex() + 50;
		return;
	}
	if ((mh.tick % 5) == 0) mh_readcmds();
	while (!mh.q.empty()) {
		std::string c = mh.q.front();
		if (mh.state == ST_TEXT && (mh_isanswer(c) || c == "ESC")) {
			mh.q.pop_front();
			if (c == "DUMP") { mh_dump(ST_TEXT, mh.tx_ss, mh.tx_sp, mh.tx_bp, mh.tx_retip, mh.tx_retcs); continue; }
			if (c == "ESC") {
				mh.keyq.push_back(KBD_esc); mh.state = ST_TEXT_TYPING;
				mh_log("TEXT escape (keep the offered text)");
				return;
			}
			if (mh_starts(c, "TEXT ")) {
				std::string w = c.substr(5);
				std::deque<int> ks; bool ok = !w.empty() && w.size() <= 11 && (int)w.size() <= (int)mh.tx_maxlen;
				for (size_t k = 0; ok && k < w.size(); k++) { int kk = mh_charkey(w[k]); if (kk < 0) ok = false; else ks.push_back(kk); }
				if (!ok || w[0] == ' ') { mh_log("REJECT TEXT: 1..%d letters, digits, space, '-' or '.' (not starting with a space)", mh.tx_maxlen < 11 ? mh.tx_maxlen : 11); continue; }
				mh.keyq.push_back(KBD_backspace);
				for (size_t k = 0; k < ks.size(); k++) mh.keyq.push_back(ks[k]);
				mh.keyq.push_back(KBD_enter);
				mh.state = ST_TEXT_TYPING;
				mh_log("TEXT typing %u characters", (unsigned)w.size());
				return;
			}
			mh_log("REJECT %s: the text editor is up (use TEXT word or ESC)", c.c_str());
			continue;
		}
		if (mh_starts(c, "TEXT ")) {
			if (mh.state == ST_TEXT_TYPING) return;
			mh.q.pop_front(); mh_log("REJECT TEXT: no text editor is up"); continue;
		}
		if (mh_isanswer(c)) {
			if (mh.state == ST_ANYKEY && (c == "DUMP" || c == "CONT")) {
				mh.q.pop_front();
				if (c == "DUMP") { mh_dump(ST_ANYKEY, mh.ak_ss, mh.ak_sp, mh.ak_bp, mh.ak_retip, mh.ak_retcs); continue; }
				KEYBOARD_AddKey(KBD_space, true); KEYBOARD_AddKey(KBD_space, false);
				mh.state = ST_ANYKEY_CONT;
				mh_log("CONT anykey");
				mh.sleep_until = PIC_FullIndex() + 60;
				return;
			}
			return;   /* other answers wait for the input wait */
		}
		mh.q.pop_front();
		if (mh.secret && (mh_starts(c, "KEY ") || mh_starts(c, "CLICK ") || mh_starts(c, "MOVE "))) {
			mh_log("REJECT (command withheld): the copy check is up; natural input is refused, answer with SECRET");
			continue;
		}
		char a[64] = {0}; int x = 0, y = 0; char rb[8] = {0};
		if (sscanf(c.c_str(), "KEY %63s", a) == 1) {
			KBD_KEYS k = mh_key(a);
			mh_log("CMD KEY %s%s", a, k == KBD_NONE ? " (unknown)" : "");
			if (k != KBD_NONE) { KEYBOARD_AddKey(k, true); KEYBOARD_AddKey(k, false); }
			mh.sleep_until = PIC_FullIndex() + 60;
			return;
		} else if (sscanf(c.c_str(), "CLICK %d %d %7s", &x, &y, rb) >= 2) {
			Bit8u btn = (rb[0] == 'R') ? 1 : 0;
			Mouse_SetAbs320(x, y);
			Mouse_ButtonPressed(btn);
			mh.release_pending = (btn << 8) | 8;
			mh_log("CMD CLICK %d %d %s", x, y, btn ? "R" : "L");
			mh.sleep_until = PIC_FullIndex() + 200;
			return;
		} else if (sscanf(c.c_str(), "MOVE %d %d", &x, &y) == 2) {
			Mouse_SetAbs320(x, y);
			mh_log("CMD MOVE %d %d", x, y);
		} else if (sscanf(c.c_str(), "SLEEP %d", &x) == 1) {
			mh.sleep_until = PIC_FullIndex() + x;
			return;
		} else if (c == "SHOT") {
			MOOHOOK_Shot();
		} else if (sscanf(c.c_str(), "MARK %63s", a) == 1) {
			mh_log("MARK %s", a);
		} else if (c == "STATUS") {
			mh_log("STATUS prog=%s passes=%u fields=%u state=%d", mh.prog >= 0 ? moo_progs[mh.prog].name : "-", mh.passes, mh.lastcnt ? mh.lastcnt - 1 : 0, mh.state);
		} else if (c == "QUIT") {
			mh_log("QUIT");
			exit(0);
		} else {
			mh_log("CMD ignored");
		}
	}
}

static void mh_init(void) {
	mh.init = true; mh.prog = -1; mh.state = ST_RUN;
	const char *l = getenv("MOOHOOK_LOG"), *c = getenv("MOOHOOK_CMD"), *e = getenv("MOOHOOK_EXE"), *d = getenv("MOOHOOK_DUMP");
	if (l) mh.log = fopen(l, "a");
	if (c) mh.cmdpath = c;
	if (e) mh.exedir = e;
	if (d) mh.dumppath = d;
	{ const char *sp = getenv("MOOHOOK_SECRET"); if (sp) mh.secretpath = sp; }
	mh.lin_hook = mh.lin_tail = mh.lin_hover = mh.lin_anykey = mh.lin_anyret = mh.lin_text = mh.lin_textret = 0xffffffff;
	if (mh.log) { mh_log("START v5"); PIC_AddEvent(mh_tick, 10.0f); }
}

static void mh_settail(const MooProg &p, PhysPt dg, int v, const std::string &c) {
	mem_writew(dg + p.sel, 0xffff);
	mem_writew(dg + p.d10, 0);
	reg_si = (Bit16u)v;
	reg_eip = p.tail_off;
	mh.state = ST_RUN;
	if (mh.secret) {
		mh_log("ANSWER %s cmd=%s (withheld: copy check)", p.name, c == "SECRET" ? "SECRET" : "?");
		mh_log("RET %s withheld via=hook", p.name);
		return;
	}
	mh_log("ANSWER %s cmd=%s", p.name, c.c_str());
	mh_log("RET %s %d via=hook", p.name, v);
}

static bool mh_at_hook(void) {
	const MooProg &p = moo_progs[mh.prog];
	Bit16u dsv = SegValue(ds);
	PhysPt dg = (PhysPt)dsv << 4;
	Bit16u n = mem_readw(dg + p.cnt);
	Bit16u toff = mem_readw(dg + p.tbl), tseg = mem_readw(dg + p.tbl + 2);
	PhysPt t = ((PhysPt)tseg << 4) + toff;
	PhysPt sbase = (PhysPt)SegValue(ss) << 4;
	Bit16u rip = mem_readw(sbase + reg_bp + 2), rcs = mem_readw(sbase + reg_bp + 4);
	mh.passes++;
	mh.state = ST_WAIT;
	mh.secret = mh_inspot(SPOT_COPYCHECK, rcs, rip);
	mh.at_starmap = mh_inspot(SPOT_STARMAP, rcs, rip);
	Bit32u sig = 2166136261u ^ n;
	for (Bitu i = 1; i < n && i < 200; i++)
		for (Bitu k = 0; k < 0x26; k++) { sig ^= mem_readb(t + i * 0x26 + k); sig *= 16777619u; }
	bool same = (sig == mh.lastsig && n == mh.lastcnt);
	mh.stable = same ? mh.stable + 1 : 0;
	if (!same) {
		mh.lastsig = sig; mh.lastcnt = n; mh.hover_logged = false;
		mh_log("TABLE %s pass=%u ds_ok=%d mousemode=%d rclickmode=%d caller_relseg=%04x:%04x fields=%u",
			p.name, mh.passes, dsv == (Bit16u)(mh.loadseg + p.dgpara), mem_readw(dg + p.mousemode), mem_readw(dg + p.rclick),
			(Bit16u)(rcs - mh.loadseg), rip, n ? n - 1 : 0);
		if (mh.secret) mh_log("SECRET-SCREEN copy check: answers and returns on this screen are withheld from the log");
	}
	if (PIC_FullIndex() < mh.sleep_until) return false;
	if (mh.q.empty() || !mh_isanswer(mh.q.front())) return false;
	std::string c = mh.q.front(); mh.q.pop_front();
	if (c == "SECRET" && !mh.secret) {
		if (!mh.secretpath.empty()) remove(mh.secretpath.c_str());
		mh_log("REJECT SECRET: no copy check is up (the secret file was deleted unread)");
		return false;
	}
	if (mh.secret && c != "DUMP" && c != "SECRET") {
		mh_log("REJECT (command withheld): the copy check is up; only SECRET answers it");
		return false;
	}
	if (c == "SECRET") {
		/* read the one-line answer, delete the file at once, never log its content */
		char line[64] = {0}; bool got = false;
		FILE *sf = mh.secretpath.empty() ? NULL : fopen(mh.secretpath.c_str(), "r");
		if (sf) { got = fgets(line, sizeof line, sf) != NULL; fclose(sf); remove(mh.secretpath.c_str()); }
		if (!got) { mh_log("REJECT SECRET: no secret answer file"); return false; }
		c = line;
		while (!c.empty() && (c[c.size() - 1] == '\n' || c[c.size() - 1] == '\r')) c.erase(c.size() - 1);
		if (!mh_starts(c, "ANS ")) { mh_log("REJECT SECRET: the secret answer is not a field answer"); return false; }
		int si = atoi(c.c_str() + 4);
		if (si < 1 || si >= (int)n) { mh_log("REJECT SECRET: no such field"); return false; }
		PhysPt se = t + si * 0x26;
		Bit16u sk = mem_readw(se + 8);
		if (!(sk == 0 || sk == 5 || sk == 7) || ((Bit16s)mem_readw(se) == 500 && (Bit16s)mem_readw(se + 2) == 500)) {
			mh_log("REJECT SECRET: the secret answer names a field that is not a boxed button"); return false; }
		Bit16s x0 = mem_readw(se), y0 = mem_readw(se + 2), x1 = mem_readw(se + 4), y1 = mem_readw(se + 6);
		int cx = x0 + (x1 - x0) / 2, cy = y0 + (y1 - y0) / 2;
		mem_writew(dg + p.ptrx, (Bit16u)cx); mem_writew(dg + p.ptrx + 2, (Bit16u)cy);
		Mouse_SetAbs320(cx, cy);
		mh_settail(p, dg, si, "SECRET");
		return true;
	}
	if (c == "DUMP") {
		/* a screen rebuilds its table during its first passes: export only a table seen twice in a row */
		if (mh.stable < 2) { mh.q.push_front(c); return false; }
		mh.dumpsig = sig;
		mh_dump(ST_WAIT, SegValue(ss), reg_sp, reg_bp, rip, rcs); return false;
	}
	if (c == "CONT") { mh_log("REJECT CONT: no any-key wait is up"); return false; }
	int v = 0, idx = 0, a1 = 0, a2 = 0;
	if (c == "ESC") { mh_settail(p, dg, -1, c); return true; }
	if (c == "NONE") { mh_settail(p, dg, 0, c); return true; }
	/* field answers refer to the table of the last export: wait (up to 200 passes) for that table */
	if (mh.dumpsig != 0 && sig != mh.dumpsig) {
		if (++mh.waitpasses < 200) { mh.q.push_front(c); return false; }
		mh.waitpasses = 0;
		mh_log("REJECT %s: the screen changed since the last export", c.c_str()); return false;
	}
	mh.waitpasses = 0;
	int want = -1;   /* -1: plain ANS */
	if (mh_starts(c, "ANS ")) idx = atoi(c.c_str() + 4);
	else if (sscanf(c.c_str(), "SLIDER %d %d", &idx, &a1) == 2) want = 6;
	else if (sscanf(c.c_str(), "GRID %d %d %d", &idx, &a1, &a2) == 3) want = 11;
	else { mh_log("REJECT %s: bad command", c.c_str()); return false; }
	if (idx < 1 || idx >= (int)n) { mh_log("REJECT %s: no such field (fields=%u)", c.c_str(), n ? n - 1 : 0); return false; }
	PhysPt e = t + idx * 0x26;
	Bit16u kind = mem_readw(e + 8);
	if (kind == 8) { mh_log("REJECT %s: hidden typed word (deny list)", c.c_str()); return false; }
	/* a field with no on-screen box (x0 = y0 = 500) is a keyboard-only shortcut that no click
	 * can reach (hidden save-to-slot, scrap-bases and info keys among them). Runtime-checked:
	 * the game acts on such a field if it is returned, so they are all refused unless a
	 * reviewed shortcut is allowed by name below. */
	if ((Bit16s)mem_readw(e) == 500 && (Bit16s)mem_readw(e + 2) == 500) {
		/* allowlist: only the star map's two ordinary hotkeys (codes 22, 23), matched by
		 * hotkey byte against the game's own strings and only if that key is unique. */
		const char *what = NULL;
		if (mh.at_starmap && kind == 7) {
			Bit8u hk = mem_readb(e + 0x24);
			static const struct { Bit16u str; const char *name; } allow[] = {
				{ 0x4ee2, "star map code 23 (information page)" }, { 0x4f98, "star map code 22 (bases yes/no)" } };
			for (int a = 0; a < 2 && !what; a++) {
				Bit8u want = mem_readb(dg + allow[a].str);
				if (want >= 'a' && want <= 'z') want -= 32;
				if (hk == 0 || hk != want) continue;
				int same = 0;
				for (Bitu j = 1; j < n && j < 400; j++) {
					PhysPt ej = t + j * 0x26;
					if ((Bit16s)mem_readw(ej) == 500 && (Bit16s)mem_readw(ej + 2) == 500 && mem_readw(ej + 8) == 7 && mem_readb(ej + 0x24) == hk) same++;
				}
				if (same == 1) what = allow[a].name;
			}
		}
		if (!what) { mh_log("REJECT %s: keyboard-only field not on the allowlist (deny list)", c.c_str()); return false; }
		mh_log("ALLOW %s: keyboard-only field on the allowlist: %s", c.c_str(), what);
	}
	if (kind == 4) { mh_log("REJECT %s: text entry is out of scope", c.c_str()); return false; }
	if (want == -1 && (kind == 6 || kind == 11)) { mh_log("REJECT %s: kind %u needs SLIDER or GRID", c.c_str(), kind); return false; }
	if (want != -1 && kind != want) { mh_log("REJECT %s: field is kind %u", c.c_str(), kind); return false; }
	if (kind > 11) { mh_log("REJECT %s: unknown kind %u", c.c_str(), kind); return false; }
	Bit16u ptr = mem_readw(e + 0x1a);
	switch (kind) {
	case 1: mem_writew(dg + ptr, mem_readw(dg + ptr) == 0 ? 1 : 0); break;
	case 2: if (mem_readw(dg + ptr) == 0) mem_writew(dg + ptr, 1); break;
	case 3: {
		/* a radio button is pressed as a real left click at its centre, because some screens (the
		   races screen's spy missions) only take the choice from the game's own click handling; a
		   returned field number alone is undone by the screen's next copy. The game returns it itself. */
		Bit16s rx0 = mem_readw(e), ry0 = mem_readw(e + 2), rx1 = mem_readw(e + 4), ry1 = mem_readw(e + 6);
		Mouse_SetAbs320(rx0 + (rx1 - rx0) / 2, ry0 + (ry1 - ry0) / 2);
		Mouse_ButtonPressed(0);
		mh.release_pending = 8;
		mh.sleep_until = PIC_FullIndex() + 200;
		mh_log("RADIO field %d pressed as a click at its centre", idx);
		return false; }
	case 9: mem_writew(dg + ptr, mem_readw(e + 0x18)); break;
	case 10:
		if (mem_readw(e + 0x12) == 0) { mh_log("REJECT %s: list item is disabled", c.c_str()); return false; }
		mem_writew(dg + ptr, mem_readw(e + 0x18)); break;
	case 6: {
		Bit16s lo = mem_readw(e + 0x16), hi = mem_readw(e + 0x18);
		int val = a1; if (val < lo) val = lo; if (val > hi) val = hi;
		Bit16u vseg = mem_readw(e + 0x1a), voff = mem_readw(e + 0x22);
		mem_writew(((PhysPt)vseg << 4) + voff, (Bit16u)val);
		mh_log("SLIDER field %d set %d (range %d..%d)", idx, val, lo, hi);
		break; }
	case 11: {
		Bit16u px = mem_readw(e + 0x1c), py = mem_readw(e + 0x1e);
		mem_writew(dg + px, (Bit16u)a1); mem_writew(dg + py, (Bit16u)a2);
		mh_log("GRID field %d cell %d,%d", idx, a1, a2);
		break; }
	default: break;
	}
	v = (kind == 9) ? (Bit16s)mem_readw(e + 0x16) : idx;
	Bit16s x0 = mem_readw(e), y0 = mem_readw(e + 2), x1 = mem_readw(e + 4), y1 = mem_readw(e + 6);
	if (!(x0 == 500 && y0 == 500)) {
		int cx = x0 + (x1 - x0) / 2, cy = y0 + (y1 - y0) / 2;
		if (kind == 11) { cx = x0 + a1 * (Bit16s)mem_readw(e + 0x18); cy = y0 + a2 * (Bit16s)mem_readw(e + 0x1a); }
		mem_writew(dg + p.ptrx, (Bit16u)cx); mem_writew(dg + p.ptrx + 2, (Bit16u)cy);
		Mouse_SetAbs320(cx, cy);
	}
	mh_settail(p, dg, v, c);
	return true;
}

static void mh_at_tail(void) {
	Bit16s v = (Bit16s)reg_si;
	mh.state = ST_RUN;
	if (v != 0) {
		if (mh.secret) mh_log("RET %s withheld via=game", moo_progs[mh.prog].name);
		else mh_log("RET %s %d via=game", moo_progs[mh.prog].name, v);
	}
}

static void mh_at_anykey(void) {
	PhysPt sbase = (PhysPt)SegValue(ss) << 4;
	mh.ak_ss = SegValue(ss); mh.ak_sp = reg_sp; mh.ak_bp = reg_bp;
	mh.ak_retip = mem_readw(sbase + reg_sp); mh.ak_retcs = mem_readw(sbase + reg_sp + 2);
	mh.lin_anyret = ((PhysPt)mh.ak_retcs << 4) + mh.ak_retip;
	mh.state = ST_ANYKEY;
	mh_log("ANYKEY caller_relseg=%04x:%04x caller_fileoff=%ld", (Bit16u)(mh.ak_retcs - mh.loadseg), mh.ak_retip,
		mh_callsite(mh.lin_anyret));
}

static void mh_at_text(void) {
	PhysPt sbase = (PhysPt)SegValue(ss) << 4;
	mh.tx_ss = SegValue(ss); mh.tx_sp = reg_sp; mh.tx_bp = reg_bp;
	mh.tx_retip = mem_readw(sbase + reg_sp); mh.tx_retcs = mem_readw(sbase + reg_sp + 2);
	mh.tx_maxlen = mem_readw(sbase + reg_sp + 12);
	mh.lin_textret = ((PhysPt)mh.tx_retcs << 4) + mh.tx_retip;
	mh.state = ST_TEXT; mh.keyq.clear();
	mh_log("TEXTWAIT caller_relseg=%04x:%04x caller_fileoff=%ld maxlen=%u", (Bit16u)(mh.tx_retcs - mh.loadseg), mh.tx_retip,
		mh_callsite(mh.lin_textret), mh.tx_maxlen);
}

static inline bool MOOHOOK_Check(PhysPt lin) {
	if (GCC_UNLIKELY(!mh.init)) mh_init();
	if (GCC_LIKELY(lin != mh.lin_hook && lin != mh.lin_tail && lin != mh.lin_hover && lin != mh.lin_anykey && lin != mh.lin_anyret
		&& lin != mh.lin_text && lin != mh.lin_textret)) return false;
	if (mh.prog < 0) return false;
	if (lin == mh.lin_textret) {
		if (SegValue(cs) == mh.tx_retcs && (mh.state == ST_TEXT || mh.state == ST_TEXT_TYPING)) {
			mh.state = ST_RUN; mh.lin_textret = 0xfffffffb; mh.keyq.clear();
			mh_log("TEXT-DONE ret=%d", (Bit16s)reg_ax);
		}
		return false;
	}
	if (lin == mh.lin_anyret) {
		if (SegValue(cs) == mh.ak_retcs && (mh.state == ST_ANYKEY || mh.state == ST_ANYKEY_CONT)) {
			mh.state = ST_RUN; mh.lin_anyret = 0xfffffffd;
			mh_log("ANYKEY-DONE");
		}
		return false;
	}
	if (SegValue(cs) != (Bit16u)(mh.loadseg + moo_progs[mh.prog].segpara)) return false;
	if (lin == mh.lin_hook) return mh_at_hook();
	if (lin == mh.lin_anykey) { mh_at_anykey(); return false; }
	if (lin == mh.lin_text) { mh_at_text(); return false; }
	if (lin == mh.lin_hover) return false;
	mh_at_tail();
	return false;
}
#endif
