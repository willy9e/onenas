"""Under which name the two halves of a Live Photo go into a folder.

To the NAS a Live Photo is two files, a photo and a clip of some three seconds, and only their name makes them one: OneNAS
plays IMG_7.MOV with the IMG_7.HEIC beside it (routes/common.py). But each half comes by itself, and got its number by
itself where a name was taken. Two phones have an IMG_7: the second one's photo became "IMG_7 (2).HEIC", and its clip, whose
name was free, was played with the first one's photo. So for a half a name is taken too when it's another picture's.
(The import has a rule of its own, importer._spot: it knows from the export what belongs together, and from when it is.)"""
from __future__ import annotations

import os
from collections.abc import Collection, Iterator

from . import config, formats
from .importer import CLIP, STILL, _inside

HALVES = STILL + CLIP
SMALL, SHORT = 50_000_000, 10       # a clip has fewer bytes and seconds than this (routes/common.py), or it's a film
LOOKS = 20                          # in a long row of numbered names, no more than this many are looked into


def is_half(name: str) -> bool:
    return name.lower().endswith(HALVES)


def _ending(path: str) -> str:
    return os.path.splitext(path)[1].lower()


def numbered(want: str) -> Iterator[tuple[str, list[str] | None]]:
    """The names a file bound for `want` can get, in the order organize._unique gives them ("IMG_7 (2).MOV"), up to the first
    that has nothing to do with anything there. With each the photos and clips that would be a Live Photo with it, or None
    when the name itself is taken."""
    base, ext = os.path.splitext(want)
    at, n = want, 1
    while True:
        beside = None
        if not os.path.lexists(at):
            stem = at.removesuffix(ext)
            names = [(stem + x, stem + x.upper()) for x in HALVES] if is_half(want) else []
            beside = [there for two in names if (there := next(filter(os.path.isfile, two), ""))]
        yield at, beside
        if beside == []:
            return
        n += 1
        at = f"{base} ({n}){ext}"


def _together(a: float | None, b: float | None) -> bool | None:
    """Were two taken at the same moment? A clip begins a second or two before its photo. None when nobody can tell: one of
    them doesn't say, or they're whole quarters of an hour apart. A clip that only says when it was in UTC is that far from
    its photo, which goes by the phone's clock."""
    if not a or not b:
        return None
    off = abs(a - b)
    return off < 5 or (None if off < 14 * 3600 and not 5 <= off % 900 <= 895 else False)


def _film(path: str, ext: str) -> bool:
    """A video that's nobody's other half: a film, maybe with its poster beside it."""
    return ext in CLIP and (os.path.getsize(path) >= SMALL or formats._video_seconds(path) >= SHORT)


def spot(src: str, want: str, along: Collection[str] = ()) -> str:
    """Where a file that's at `src` goes when it's bound for `want`: there, or under the first number that's no other picture's.
    With its own other half, when that's there already: the two say when they were taken. Where that can't be told, a name
    that's free is taken, like any file's. But of several photos without a clip, a clip goes with the one that came last (and
    the other way round): that's how the halves are sent, one right after the other. `along` are the endings of its other
    halves when they're moved with it: their names have to be free under that number too."""
    ext, maybe, looks = _ending(want), list[tuple[float, int, str]](), 0
    mine: float | None = None
    film: bool | None = None
    try:
        if not is_half(want) or ext in CLIP and os.path.getsize(src) >= SMALL:
            return want
        for n, (at, beside) in enumerate(numbered(want), 1):
            if beside is None or any(os.path.lexists(os.path.splitext(at)[0] + e) for e in along):
                continue
            if not beside:
                maybe.append((-1, n, at))               # nothing is there: this one, if none of those before it will do
                break
            looks += 1
            if looks > LOOKS:
                continue
            if looks == 1:
                mine = _inside(src, ext)
            same = {p: _together(mine, _inside(p, _ending(p))) if mine else None for p in beside}
            if any(same.values()):
                return at
            if any(s is False and not _film(p, _ending(p)) for p, s in same.items()):
                film = _film(src, ext) if film is None else film
                if film:
                    return want
                continue                                # another picture's
            stills, clips = (any(_ending(p) in kind for p in beside) for kind in (STILL, CLIP))
            if along or ext in CLIP and clips:
                continue                                # its own other half comes with it, or the photo there has its clip
            alone = clips and not stills if ext in STILL else True
            came = max(os.lstat(p).st_ctime for p in beside) if alone else 0
            maybe.append((came, n if alone else -n, at))
    except OSError:                                     # one of them went away just now
        pass
    return max(maybe)[2] if maybe else want


def place(src: str, to: str, along: Collection[str] = ()) -> str:
    """The same for a move, whose paths are the ones in the main folder."""
    return os.path.relpath(spot(os.path.join(config.DATA_ROOT, src), os.path.join(config.DATA_ROOT, to), along), config.DATA_ROOT)
