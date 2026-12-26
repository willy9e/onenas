"""Copies of DVDs: a VIDEO_TS folder, as it is on the disc.

A disc's movie is cut into pieces of 1 GB: VTS_01_1.VOB, VTS_01_2.VOB and so on, where 01 is the title set. VTS_01_0.VOB and
VIDEO_TS.VOB are menus. The biggest title set is the movie, the others are trailers and extras. Its first piece stands for
the whole: the Library lists only that one, and the player plays the pieces after it as one video. How long it lasts is
in VTS_01_0.IFO, as the clock inside the pieces may start over on the way.
"""
from __future__ import annotations

import os
import posixpath
import re

from . import config

PIECE = re.compile(r"VTS_(\d\d)_([1-9])\.VOB", re.I)                            # not the menus, whose last number is 0
PART = re.compile(r"(?:VTS_\d\d_\d|VIDEO_TS)\.VOB", re.I)                       # the menus too
DISC = re.compile(r"video_ts|(?:cd|dis[ck]|dvd)[ ._-]?\d{1,2}", re.I)           # folders that don't say what's on it

_AT = "CASE WHEN strpos({0}.path, '/') > 0 THEN regexp_replace({0}.path, '/[^/]*$', '') ELSE '' END"            # as items_parent_idx has it
IS_PART = r"(i.ext = '.vob' AND i.name ~* '^(VTS_\d\d_\d|VIDEO_TS)\.VOB$')"
IS_FIRST = r"i.name ~* '^VTS_\d\d_1\.VOB$'"
# The first piece of the biggest title set in its folder
IS_MAIN = rf"""({IS_FIRST} AND upper(left(i.name, 6)) = (SELECT upper(left(o.name, 6)) FROM items o
                WHERE {_AT.format('o')} = {_AT.format('i')} AND o.name ~* '^VTS_\d\d_[1-9]\.VOB$'
                GROUP BY 1 ORDER BY sum(o.size) DESC, 1 LIMIT 1))"""


def is_part(name: str) -> bool:
    return bool(PART.fullmatch(name))


def top(folder: str) -> str:
    """The folder that says what's on the disc: "Heat (1995)" for "Heat (1995)/Disc 1/VIDEO_TS"."""
    while DISC.fullmatch(posixpath.basename(folder)) and posixpath.dirname(folder):
        folder = posixpath.dirname(folder)
    return folder


def pieces(full: str) -> list[str]:
    """The files that make up the video this one begins, in order. Just itself when it isn't the first piece of a DVD's."""
    folder, name = os.path.split(full)
    m = PIECE.fullmatch(name)
    if not m or m.group(2) != "1" or "|" in full:           # "|" is what ffmpeg has between two files
        return [full]
    try:
        there = {n.upper(): n for n in os.listdir(folder) if PIECE.fullmatch(n)}
    except OSError:
        return [full]
    out = [full]
    for i in range(2, 10):
        n = there.get(f"VTS_{m.group(1)}_{i}.VOB")
        p = os.path.join(folder, n) if n else ""
        if not n or "|" in n or os.path.islink(p) or not os.path.isfile(p):
            break
        out.append(p)
    return out


def source(full: str) -> str:
    """What to give ffmpeg to play it: the file, or all the pieces of a DVD's as one."""
    ps = pieces(full)
    return "concat:" + "|".join(ps) if len(ps) > 1 else full


def length(path: str) -> float | None:
    """How many seconds the title set lasts that this piece is of, as the disc itself says."""
    folder, name = os.path.split(os.path.join(config.DATA_ROOT, path))
    if not (m := PIECE.fullmatch(name)):
        return None
    want = f"VTS_{m.group(1)}_0."
    try:
        for n in sorted((n for n in os.listdir(folder) if n.upper() in (want + "IFO", want + "BUP")), key=str.upper, reverse=True):      # .BUP is a copy
            p = os.path.join(folder, n)
            if os.path.islink(p) or not os.path.isfile(p):
                continue
            with open(p, "rb") as f:
                if secs := _longest(f.read(4_000_000)):
                    return secs
    except OSError:
        pass
    return None


def _longest(b: bytes) -> float | None:
    """The longest program in a VTS_xx_0.IFO: its hours, minutes and seconds are written as they're read."""
    if b[:12] != b"DVDVIDEO-VTS":
        return None
    num = lambda at, n: int.from_bytes(b[at:at + n], "big")
    table = num(0xCC, 4) * 2048
    best = 0
    for i in range(min(num(table, 2), 999) if table else 0):
        at = table + num(table + 8 + 8 * i + 4, 4)
        t = b[at + 4:at + 7].hex()
        if len(t) == 6 and t.isdigit():
            best = max(best, int(t[:2]) * 3600 + int(t[2:4]) * 60 + int(t[4:]))
    return float(best) or None
