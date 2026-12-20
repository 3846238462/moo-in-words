#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read the layout of a Borland C++ DOS executable (MZ) that carries code overlays.

What it reads:

MZ header (28 bytes, little-endian), in file order: signature "MZ",
last_page_extra_bytes, num_pages, num_relocations, header_size (in
16-byte paragraphs), min_allocation, max_allocation, initial_ss,
initial_sp, checksum, initial_ip, initial_cs, ofs_relocations,
overlay_id. The load image runs from header_size * 16 to
num_pages * 512, less (512 - last_page_extra_bytes) when that is not 0.

Overlay header (16 bytes), straight after the load image: tag "FBOV",
region_size (u32, bytes of overlay data after this header),
table_at (u32, file offset of the segment table), table_count (i32).

Segment table: table_count entries of 8 bytes: para, end, kind, start
(each u16). kind 0 = data, 1 = code, 3 = overlay entry block,
4 = overlay segment.

Overlay entry block (a kind-3 entry), in the load image at
header_size * 16 + para * 16, end bytes long: a 32-byte head (bytes
CD 3F 00 00, payload_rel u32, size u16, two spare u16, 18 zero bytes),
then (end - 32) / 5 entries of 5 bytes (CD 3F, target u16, 0). The
overlay's code lies at file offset (image end + 16) + payload_rel,
size bytes long; each entry's target is an offset inside it.

Every extent is checked against the file before it is used, and any
failed check raises FormatError (no bare asserts, so `python -O`
behaves the same). The checks: a legal last-page count (0..511); a
relocation table outside the fixed header fields and inside the
header; relocation sites, resident segments (kinds 0, 1, 3) and entry
blocks inside the load image; region_size equal to the bytes after
the overlay header; no inverted extent (start above end); every entry
target inside its overlay. parse() also takes the file's bytes
(data=) so a caller can parse the exact copy it has already read.

References, for facts only (no code or text was taken from either):
the CC0-licensed "DOS MZ executable" description in the Kaitai Struct
format gallery (formats.kaitai.io/dos_mz) for the MZ header, and
dis86 (github.com/xorvoid/dis86), whose MZ reader was read as a
description of the Borland overlay header and entry blocks.
"""
import struct
import sys

KINDS = {0: "data", 1: "code", 3: "entry block", 4: "overlay"}


class FormatError(ValueError):
    """The file does not satisfy the structural invariants this
    parser relies on."""


def _need(d, o, n, what):
    if o < 0 or o + n > len(d):
        raise FormatError("%s at %#x (%d bytes) outside file "
                          "(%d bytes)" % (what, o, n, len(d)))


def u16(d, o):
    _need(d, o, 2, "u16 read")
    return struct.unpack_from("<H", d, o)[0]


def i16(d, o):
    _need(d, o, 2, "i16 read")
    return struct.unpack_from("<h", d, o)[0]


def u32(d, o):
    _need(d, o, 4, "u32 read")
    return struct.unpack_from("<I", d, o)[0]


def i32(d, o):
    _need(d, o, 4, "i32 read")
    return struct.unpack_from("<i", d, o)[0]


def parse(path, data=None):
    d = open(path, "rb").read() if data is None else data
    if len(d) < 28 or d[:2] != b"MZ":
        raise FormatError("not an MZ executable (too short or "
                          "bad magic)")
    hdr = dict(
        last_page_extra_bytes=u16(d, 2), num_pages=u16(d, 4), num_relocations=u16(d, 6),
        header_size=u16(d, 8), min_allocation=u16(d, 10), max_allocation=u16(d, 12),
        initial_ss=i16(d, 14), initial_sp=u16(d, 16), checksum=u16(d, 18),
        initial_ip=u16(d, 20), initial_cs=i16(d, 22), ofs_relocations=u16(d, 24),
        overlay_id=u16(d, 26),
    )
    if hdr["last_page_extra_bytes"] > 511:
        raise FormatError(
            "last_page_extra_bytes %d is not a legal last-page byte count (0..511)"
            % hdr["last_page_extra_bytes"])
    image_start = hdr["header_size"] * 16
    if image_start < 28 or image_start > len(d):
        raise FormatError(
            "header size %d bytes is outside the file (%d bytes)"
            % (image_start, len(d)))
    if hdr["num_pages"] == 0:
        raise FormatError("header declares zero pages (num_pages == 0)")
    image_end = hdr["num_pages"] * 512
    if hdr["last_page_extra_bytes"] != 0:
        image_end -= 512 - hdr["last_page_extra_bytes"]
    if image_end < image_start or image_end > len(d):
        raise FormatError(
            "declared image extent [%#x, %#x) exceeds file size "
            "%#x" % (image_start, image_end, len(d)))
    if hdr["num_relocations"] > 0 and hdr["ofs_relocations"] < 28:
        raise FormatError(
            "relocation table starts at %#x, inside the fixed "
            "28-byte MZ header fields" % hdr["ofs_relocations"])
    rtab_end = hdr["ofs_relocations"] + 4 * hdr["num_relocations"]
    if rtab_end > image_start:
        raise FormatError(
            "relocation table [%#x, %#x) overruns the header "
            "(%#x bytes)" % (hdr["ofs_relocations"], rtab_end, image_start))
    relocs = []
    for i in range(hdr["num_relocations"]):
        off = u16(d, hdr["ofs_relocations"] + 4 * i)
        seg = u16(d, hdr["ofs_relocations"] + 4 * i + 2)
        site = image_start + seg * 16 + off
        if site + 2 > image_end:
            raise FormatError(
                "relocation %d site %#x lies outside the load "
                "image [%#x, %#x)" % (i, site, image_start, image_end))
        relocs.append((off, seg))

    ovl_hdr = None
    seg_table = []
    overlays = []
    entries = []
    if d[image_end:image_end + 4] == b"FBOV":
        if image_end + 16 > len(d):
            raise FormatError("overlay header truncated at %#x"
                              % image_end)
        ovl_hdr = dict(region_size=u32(d, image_end + 4),
                    table_at=u32(d, image_end + 8),
                    table_count=i32(d, image_end + 12))
        if ovl_hdr["table_count"] < 0:
            raise FormatError("overlay header declares a negative segment table "
                              "size (%d)" % ovl_hdr["table_count"])
        if ovl_hdr["region_size"] != len(d) - (image_end + 16):
            raise FormatError(
                "overlay header region_size %d does not equal the overlay data "
                "region size %d (file size minus image end and "
                "overlay header)" % (ovl_hdr["region_size"],
                                  len(d) - (image_end + 16)))
        _need(d, ovl_hdr["table_at"], 8 * ovl_hdr["table_count"],
              "segment table")
        for i in range(ovl_hdr["table_count"]):
            o = ovl_hdr["table_at"] + 8 * i
            seg_table.append(dict(para=u16(d, o), end=u16(d, o + 2),
                                kind=u16(d, o + 4),
                                start=u16(d, o + 6)))
        for i, s in enumerate(seg_table):
            if s["kind"] not in KINDS:
                raise FormatError(
                    "segment table entry %d has unknown kind %d" % (i, s["kind"]))
            if s["kind"] == 4:
                # kind 4 entries describe overlay segments, which the
                # overlay manager places at run time; their para/end
                # are not extents in the load image.
                continue
            base = image_start + 16 * s["para"]
            if base + s["end"] > image_end:
                raise FormatError(
                    "segment table entry %d (%s) extent [%#x, %#x) lies "
                    "outside the load image [%#x, %#x)"
                    % (i, KINDS[s["kind"]], base,
                       base + s["end"], image_start, image_end))
            if s["start"] > s["end"]:
                raise FormatError(
                    "segment table entry %d (%s) has start %#x above "
                    "end %#x (an inverted extent)"
                    % (i, KINDS[s["kind"]], s["start"],
                       s["end"]))
        overlay_region = image_end + 16  # first byte after the 16-byte overlay header
        if overlay_region > len(d):
            raise FormatError("overlay code region would begin past "
                              "the end of the file")
        for s in seg_table:
            if s["kind"] != 3:
                continue
            base = image_start + 16 * s["para"]
            if s["end"] < 32 or base + s["end"] > image_end:
                raise FormatError(
                    "entry block at paragraph %#x [%#x, %#x) lies "
                    "outside the load image"
                    % (s["para"], base, base + s["end"]))
            blk = d[base:base + s["end"]]
            if blk[:4] != bytes([0xCD, 0x3F, 0x00, 0x00]):
                raise FormatError(
                    "entry block at paragraph %#x does not open with CD 3F 00 00" % s["para"])
            if blk[14:32] != bytes(18):
                raise FormatError(
                    "entry block at paragraph %#x: head bytes 14..31 are not zero"
                    % s["para"])
            payload_rel = u32(blk, 4)
            ov_size = u16(blk, 8)
            if (s["end"] - 32) % 5 != 0:
                raise FormatError(
                    "entry block at paragraph %#x: length after its "
                    "32-byte head is not a multiple of 5" % s["para"])
            n = (s["end"] - 32) // 5
            payload_at = overlay_region + payload_rel
            if payload_at + ov_size > len(d):
                raise FormatError(
                    "overlay code for entry block %#x [%#x, %#x) "
                    "lies outside the file"
                    % (s["para"], payload_at, payload_at + ov_size))
            ov = dict(block_para=s["para"], size=ov_size,
                      payload_rel=payload_rel,
                      payload_at=payload_at,
                      spare1=u16(blk, 10), spare2=u16(blk, 12),
                      n_entries=n)
            overlays.append(ov)
            oi = len(overlays) - 1
            for i in range(n):
                e = blk[32 + 5 * i: 32 + 5 * i + 5]
                if e[:2] != bytes([0xCD, 0x3F]):
                    raise FormatError(
                        "entry %d of block %#x does not open with CD 3F"
                        % (i, s["para"]))
                if e[4] != 0:
                    raise FormatError(
                        "entry %d of block %#x: last byte is not zero"
                        % (i, s["para"]))
                dest = u16(e, 2)
                if dest >= ov_size:
                    raise FormatError(
                        "entry %d of block %#x targets offset "
                        "%#x, outside its overlay (%d bytes)" % (i, s["para"], dest, ov_size))
                entries.append(dict(overlay=oi,
                                  block_para=s["para"],
                                  entry_at=32 + 5 * i,
                                  target=dest))
    return dict(path=path, size=len(d), hdr=hdr,
                image_start=image_start, image_end=image_end, relocs=relocs,
                ovl_hdr=ovl_hdr, seg_table=seg_table, overlays=overlays,
                entries=entries,
                overlay_region=(image_end + 16) if ovl_hdr else None)


def report(p):
    h = p["hdr"]
    print(f"=== {p['path']} ({p['size']} bytes) ===")
    print(f"MZ header: last_page_extra_bytes={h['last_page_extra_bytes']} num_pages={h['num_pages']} num_relocations={h['num_relocations']} "
          f"header_size={h['header_size']} ({h['header_size']*16} hdr bytes) "
          f"min_allocation={h['min_allocation']} max_allocation=0x{h['max_allocation']:04x}")
    print(f"  SS:SP={h['initial_ss']:04x}:{h['initial_sp']:04x}  CS:IP={h['initial_cs']:04x}:{h['initial_ip']:04x}  "
          f"ofs_relocations=0x{h['ofs_relocations']:04x} overlay_id={h['overlay_id']} relocs={len(p['relocs'])}")
    print(f"  load image: file [{p['image_start']}, {p['image_end']}) "
          f"= {p['image_end'] - p['image_start']} bytes; "
          f"trailing bytes after image: {p['size'] - p['image_end']}")
    if p["ovl_hdr"]:
        f = p["ovl_hdr"]
        print(f"overlay header at file offset {p['image_end']}: region_size={f['region_size']} "
              f"table_at=0x{f['table_at']:x} table_count={f['table_count']}")
        print(f"  overlay code region from file offset {p['overlay_region']}; "
              f"region size to EOF: {p['size'] - p['overlay_region']} bytes")
        print(f"  --- segment table ({len(p['seg_table'])} entries) ---")
        print(f"  {'#':>3} {'para':>6} {'end':>7} {'start':>7}  kind")
        for i, s in enumerate(p["seg_table"]):
            print(f"  {i:3d} 0x{s['para']:04x} 0x{s['end']:04x} "
                  f"0x{s['start']:04x}  {KINDS.get(s['kind'], '?')}")
        print(f"  --- overlays ({len(p['overlays'])}) ---")
        for i, o in enumerate(p["overlays"]):
            print(f"  overlay {i}: entry block at para 0x{o['block_para']:04x} "
                  f"size={o['size']} (0x{o['size']:x}) "
                  f"payload_rel=0x{o['payload_rel']:x} "
                  f"payload_at={o['payload_at']} (0x{o['payload_at']:x}) "
                  f"entries={o['n_entries']} spare1={o['spare1']} "
                  f"spare2={o['spare2']}")
        print(f"  total entries: {len(p['entries'])}")
        from collections import defaultdict
        per = defaultdict(list)
        for e in p["entries"]:
            per[e["overlay"]].append(e["target"])
        for i in sorted(per):
            ds = sorted(per[i])
            print(f"  overlay {i} entry targets: {len(ds)} entries, "
                  f"min 0x{ds[0]:04x}, max 0x{ds[-1]:04x}")
    else:
        print("  no overlay header")
    print()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: parse_mz.py EXE [EXE ...]", file=sys.stderr)
        sys.exit(2)
    for path in sys.argv[1:]:
        try:
            report(parse(path))
        except (FormatError, OSError) as e:
            print("%s: %s" % (path, e), file=sys.stderr)
            sys.exit(1)
