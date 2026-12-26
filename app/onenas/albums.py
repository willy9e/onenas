"""Albums and sharing between the accounts on this NAS.

- Albums: photos (or any files) picked by hand, or a smart album: a saved search that fills
  itself ("Receipts 2026", "photos of Anna at the beach") and stays up to date.
- An album can be shared with other accounts here; they see it under Shared, with its photos,
  even ones outside the folders their account is limited to (the album is the permission).
- A folder can be shared with other accounts too: it then appears in their Browse and search like
  one of their own folders (accounts.scope_sql reads these), including one inside your home folder.

"Who" is the owner (owner) or an account (user:<id>), as in ui_prefs.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import FileResponse
from psycopg.types.json import Jsonb

from . import accounts, db, delivery, files, locked, organize, scanner, sensitive, thumbs
from .routes.common import _ids, _live_pairs

router = APIRouter()
# The parts of a search an album can go by: every filter the Search page can set, and its order. A part that is missing
# here is dropped without a word when a search is kept as an album (the sizes were: "Large videos" held every video).
SMART_KEYS = ("q", "kind", "category", "tag", "folder", "ext", "date_from", "date_to", "size_min", "size_max", "doc_type", "correspondent",
              "person", "sort")
SMART_MOST = 200        # characters in one part of a smart album's search
# What each part is called, when a person has to be told which one
SMART_PART = {"q": "The words to look for", "kind": "The list of kinds", "category": "The list of categories", "tag": "The list of tags",
              "folder": "The folder's path", "ext": "The file type", "date_from": "The first day", "date_to": "The last day",
              "size_min": "The smallest size", "size_max": "The largest size",
              "doc_type": "The list of document types", "correspondent": "The list of senders", "person": "The list of people", "sort": "The order"}


def me() -> str:
    u = accounts.current()
    return "owner" if u["role"] == "owner" else f"user:{u['id']}"


def my_id() -> int | None:
    u = accounts.current()
    return None if u["role"] == "owner" else int(u["id"])


def _album(c, aid: int, write: bool = False) -> dict[str, Any]:
    a = c.execute("SELECT * FROM albums WHERE id = %s", (aid,)).fetchone()
    if not a:
        raise HTTPException(404, "not found")
    mine = a["owner"] == me()
    if not mine:
        uid = my_id()
        shared = uid is not None and c.execute("SELECT 1 FROM album_shares WHERE album_id = %s AND user_id = %s", (aid, uid)).fetchone()
        if not shared and not accounts.runs_it():
            raise HTTPException(404, "not found")
        if write and not (shared and a["others_add"]) and not accounts.runs_it():
            raise HTTPException(403, "Only its owner can change this album")
    return dict(a)


FILES = "albums a JOIN album_items x ON x.album_id = a.id JOIN items i ON i.id = x.item_id"


def _hidden() -> str:
    """SQL that leaves out what the person looking isn't shown in any album (items is i): sensitive pictures for an account
    that hides them, and to all but the owner what's on a locked drive (accounts.shut_to), whoever added it."""
    return sensitive.sql("i.") + (scanner.unlocked_sql("i.path") if accounts.shut_to(accounts.current()) else "")


def _open_to(c, aids: list[int]) -> tuple[str, list[Any]]:
    """SQL (over FILES) for the files of these albums that this account may see: what it could open anyway, and
    what the account that added each one has of its own. So a file leaves an album when its adder may no longer
    see it, and what was only shared with them isn't passed on. And nothing that's hidden from it (_hidden)."""
    hide = _hidden()
    sql, args = accounts.scope_sql("i.path")
    if not sql:
        return hide, []
    ways, params = [f"(true{sql})"], list(args)
    for r in c.execute("""SELECT DISTINCT coalesce(x.added_by, a.owner) AS who FROM album_items x JOIN albums a ON a.id = x.album_id
                          WHERE a.id = ANY(%s)""", (aids,)).fetchall():
        if u := accounts.by_key(c, r["who"]):
            sql, args = accounts.scope_sql("i.path", accounts.without_shares(u))
            ways.append(f"(coalesce(x.added_by, a.owner) = %s{sql})")
            params += [r["who"], *args]
    return f"{hide} AND ({' OR '.join(ways)})", params


def _smart(a: dict[str, Any], limit: int, offset: int) -> tuple[list[dict], int]:
    """A smart album's files: its saved search, run now, as the person looking."""
    from .routes import search as s
    q = {k: str(v) for k, v in (a.get("smart") or {}).items() if k in SMART_KEYS and v not in (None, "")}
    person = q.pop("person", "")
    if person:
        q["person"] = person
    out = s._search(q.pop("q", ""), "keyword", limit=limit, offset=offset, sort=q.pop("sort", "newest") or "newest", **q)
    return out["results"], out["total"]


COLS = "i.id, i.path, i.name, i.ext, i.kind, i.size, i.mtime, i.summary, i.category, i.tags, i.sensitive"


def _cover_sql(sc: str, sp: list[Any]) -> tuple[str, list[Any]]:
    """The cover someone chose (over albums a), for as long as it can be one for the person looking. A file taken out
    of the album since, one the index no longer has, or one that account isn't shown in it (sc and sp, from
    _open_to) isn't: its thumbnail would be refused. A smart album has no files of its own: any file the account
    may see will do."""
    own, op = accounts.scope_sql("i.path")
    return f"""CASE WHEN a.smart IS NULL THEN (SELECT i.id FROM album_items x JOIN items i ON i.id = x.item_id
                                               WHERE x.album_id = a.id AND x.item_id = a.cover{sc})
                    ELSE (SELECT i.id FROM items i WHERE i.id = a.cover{sensitive.sql("i.")}{own}) END""", [*sp, *op]


@router.get("/api/albums")
def list_albums():
    uid = my_id()
    with db.connect() as c:
        aids = [r["id"] for r in c.execute("""SELECT a.id FROM albums a WHERE a.owner = %s
                                              OR EXISTS (SELECT 1 FROM album_shares s WHERE s.album_id = a.id AND s.user_id = %s)""",
                                           (me(), uid if uid is not None else -1))]
        # A file that get_album leaves out for this account doesn't count, and is no cover, chosen or newest
        sc, sp = _open_to(c, aids)
        cover, cp = _cover_sql(sc, sp)
        shown = f"album_items x JOIN items i ON i.id = x.item_id WHERE x.album_id = a.id{sc}" if sc else "album_items x WHERE x.album_id = a.id"
        rows = c.execute(f"""
            SELECT a.id, a.name, a.smart IS NOT NULL AS smart, a.owner, {cover} AS cover, a.created_at, a.others_add,
                   (SELECT count(*) FROM {shown}) AS files,
                   (SELECT array_agg(coalesce(nullif(u.display, ''), u.name) ORDER BY u.name) FROM album_shares s JOIN users u ON u.id = s.user_id WHERE s.album_id = a.id) AS shared_with,
                   (SELECT x.item_id FROM {shown} ORDER BY x.added_at DESC LIMIT 1) AS newest
            FROM albums a WHERE a.id = ANY(%s) ORDER BY lower(a.name)""", (*cp, *sp, *sp, aids)).fetchall()
        names = _owner_names(c)
        # which of the covers are marked, so the page can blur those for an account that blurs sensitive pictures
        marked = {x["id"] for x in c.execute("SELECT id FROM items WHERE id = ANY(%s) AND sensitive",
                                             ([r["cover"] or r["newest"] or 0 for r in rows],))}
    out = []
    for r in rows:
        r = dict(r)
        r["mine"] = r["owner"] == me()
        r["shared_by"] = None if r["mine"] else names.get(r["owner"], "Someone")
        r["cover"] = r["cover"] or r.pop("newest")
        r.pop("newest", None)
        r["cover_sensitive"] = r["cover"] in marked
        r["shared_with"] = r["shared_with"] or []
        out.append(r)
    return out


def _owner_names(c) -> dict[str, str]:
    names = {f"user:{r['id']}": r["name"] for r in c.execute("SELECT id, coalesce(nullif(display, ''), name) AS name FROM users")}
    names["owner"] = accounts.owner_profile(c)["name"] or "the owner"
    return names


def _rule(smart: dict[str, Any]) -> dict[str, str]:
    """A smart album's search as a request gives it, down to the parts that say something. A part that is
    too long is refused, not cut: a list cut short ends in the middle of a tag or a name, and the album
    would quietly look for something nobody asked for."""
    rule = {k: str(v) for k, v in smart.items() if k in SMART_KEYS and v is not None and str(v).strip()}
    for k, v in rule.items():
        if len(v) > SMART_MOST:
            raise HTTPException(400, f"{SMART_PART[k]} can't be longer than {SMART_MOST} characters in a smart album")
    return rule


def _looks_for(rule: dict[str, str]) -> bool:
    """Whether a smart album's search names anything to find. An order alone doesn't, nor does the top
    folder, a list with nothing in it (",") or a smallest size of nothing: the album would hold every file
    the account can see."""
    from .routes.common import _mb
    return any(organize.safe_rel(v) if k == "folder" else _mb(rule, k) > 0 if k == "size_min" else k == "q" or v.replace(",", " ").strip()
               for k, v in rule.items() if k != "sort")


def _readable(rule: dict[str, str]) -> None:
    """Refuses a smart album's search with a day or a size in it that can't be read, by the part's name. Kept, the
    album could never be opened: the search answers that at every opening (a day like 2026-13-40 was kept, from
    an address typed by hand)."""
    from .routes.common import _day, _mb
    for k, read in (("date_from", _day), ("date_to", _day), ("size_min", _mb), ("size_max", _mb)):
        if k in rule:
            read(rule, k)


@router.post("/api/albums")
def create_album(body: dict = Body(...)):
    name = (body.get("name") or "").strip()[:80]
    if not name:
        raise HTTPException(400, "Give the album a name")
    smart = body.get("smart")
    if smart is not None:
        if not isinstance(smart, dict):
            raise HTTPException(400, "bad search")
        smart = _rule(smart)
        if not _looks_for(smart):
            raise HTTPException(400, "A smart album needs something to look for")
        _readable(smart)
    ids = _ids(body, "items")
    with db.connect() as c:
        aid = c.execute("INSERT INTO albums (name, owner, smart) VALUES (%s, %s, %s) RETURNING id",
                        (name, me(), Jsonb(smart) if smart else None)).fetchone()["id"]
        if ids:
            _add(c, aid, ids)
    return {"ok": True, "id": aid}


def _paths(c, ids: list[int]) -> list[str]:
    """Where the files are that others would see of these. What was only shared with this account they don't (_open_to), so
    it takes no switch."""
    u = accounts.without_shares(accounts.current())
    return [r["path"] for r in c.execute("SELECT path FROM items WHERE id = ANY(%s)", (ids,)) if accounts.in_scope(r["path"], u)]


def _add(c, aid: int, ids: list[int]) -> int:
    ok = accounts.seen(c, ids)
    if ok and c.execute("SELECT 1 FROM albums a WHERE id = %s AND (owner <> %s OR EXISTS (SELECT 1 FROM album_shares WHERE album_id = a.id))", (aid, me())).fetchone():
        accounts.need("share", *_paths(c, ok))          # others see it there
    for i in ok:
        c.execute("INSERT INTO album_items (album_id, item_id, added_by) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (aid, i, me()))
    return len(ok)


@router.get("/api/albums/{aid}")
def get_album(aid: int, offset: int = Query(0, ge=0, le=100_000), limit: int = Query(200, ge=1, le=500)):
    from .routes import search
    with db.connect() as c:
        a = _album(c, aid)
        shared = [dict(r) for r in c.execute("SELECT u.id, coalesce(nullif(u.display, ''), u.name) AS name FROM album_shares s JOIN users u ON u.id = s.user_id WHERE s.album_id = %s ORDER BY u.name", (aid,))]
        sc, sp = _open_to(c, [aid])
        if a["smart"] is None:
            items = [dict(r) for r in c.execute(f"""SELECT {COLS} FROM {FILES} WHERE a.id = %s{sc}
                                                    ORDER BY i.mtime DESC NULLS LAST, i.id DESC LIMIT %s OFFSET %s""", (aid, *sp, limit, offset))]
            total = c.execute(f"SELECT count(*) AS n FROM {FILES} WHERE a.id = %s{sc}", (aid, *sp)).fetchone()["n"]
        else:
            items, total = _smart(a, limit, offset)
        # A Live Photo plays its few seconds here too, where the account may open that video itself: an album shared
        # with it lends it the files that were put in it, and no others.
        for it in _live_pairs(c, items):
            if "live_id" in it and not accounts.in_scope(it["path"]):
                del it["live_id"]
        names = _owner_names(c)
        chosen, cp = _cover_sql(sc, sp)
        cover = c.execute(f"SELECT {chosen} AS cover FROM albums a WHERE a.id = %s", (*cp, aid)).fetchone()["cover"]
        smart = a["smart"]
        if smart and a["owner"] != me() and not search.given(c)(smart):     # shared, it doesn't name a folder that isn't there for this account
            smart = {k: v for k, v in smart.items() if k != "folder"}
    return {"album": {"id": a["id"], "name": a["name"], "smart": smart, "mine": a["owner"] == me(), "others_add": a["others_add"],
                      "shared_by": None if a["owner"] == me() else names.get(a["owner"], "Someone"), "cover": cover},
            "items": items, "total": total, "shared_with": shared}


def _cover(c, a: dict[str, Any], cover: Any) -> int | None:
    """What a request wants on the album's front, checked: nothing (the album shows the file added last
    again), or the number of one of its files that a picture can be made of, one this account is shown there. A
    smart album holds what its search finds, for whoever is looking: there it's a file this account can see."""
    if cover is None:
        return None
    no = HTTPException(400, "An album's cover has to be one of the files in it")
    if isinstance(cover, bool) or not isinstance(cover, int):
        raise no
    if a["smart"] is None:
        sc, sp = _open_to(c, [a["id"]])
        it = c.execute(f"SELECT i.path, i.ext, i.kind FROM {FILES} WHERE a.id = %s AND i.id = %s{sc}", (a["id"], cover, *sp)).fetchone()
    else:
        it = c.execute(f"SELECT i.path, i.ext, i.kind FROM items i WHERE i.id = %s{sensitive.sql('i.')}", (cover,)).fetchone()
        if it and not accounts.in_scope(it["path"]):
            it = None
    if not it:
        raise no
    if it["kind"] not in ("image", "video") and not thumbs.can_thumb(it):
        raise HTTPException(400, "No picture can be made of that file, so it can't be the album's cover")
    return int(cover)


@router.put("/api/albums/{aid}")
def edit_album(aid: int, body: dict = Body(...)):
    with db.connect() as c:
        a = _album(c, aid, write=True)
        mine = a["owner"] == me() or accounts.runs_it()
        # The rule and the cover are checked before anything is changed: each statement is saved as it runs,
        # so a request refused after its new name was saved would leave the album half changed
        smart = _rule(body["smart"]) if "smart" in body and mine and a["smart"] is not None and isinstance(body["smart"], dict) else {}
        if smart and not _looks_for(smart):         # an empty one changes nothing, as when none is sent
            raise HTTPException(400, "A smart album needs something to look for")
        _readable(smart)
        cover = _cover(c, a, body["cover"]) if "cover" in body else None
        add, gone = _ids(body, "add"), _ids(body, "remove", None)
        if "name" in body and mine:
            name = (body.get("name") or "").strip()[:80]
            if name:
                c.execute("UPDATE albums SET name = %s WHERE id = %s", (name, aid))
        if smart:
            c.execute("UPDATE albums SET smart = %s WHERE id = %s", (Jsonb(smart), aid))
        if "cover" in body:
            c.execute("UPDATE albums SET cover = %s WHERE id = %s", (cover, aid))
        if "others_add" in body and mine:
            c.execute("UPDATE albums SET others_add = %s WHERE id = %s", (bool(body["others_add"]), aid))
        added = _add(c, aid, add) if add else 0
        if gone:
            gone = [r["item_id"] for r in c.execute("""DELETE FROM album_items WHERE album_id = %s AND item_id = ANY(%s) AND (%s OR added_by = %s)
                                                       RETURNING item_id""", (aid, gone, mine, me()))]        # others' additions stay
            # A file taken out isn't on the album's front any more, nor again when it's put back in
            c.execute("UPDATE albums SET cover = NULL WHERE id = %s AND smart IS NULL AND cover = ANY(%s)", (aid, gone))
    return {"ok": True, "added": added}


@router.delete("/api/albums/{aid}")
def delete_album(aid: int):
    with db.connect() as c:
        a = _album(c, aid)
        if a["owner"] != me() and not accounts.runs_it():
            raise HTTPException(403, "Only its owner can delete this album")
        c.execute("DELETE FROM albums WHERE id = %s", (aid,))
    return {"ok": True}


@router.put("/api/albums/{aid}/share")
def share_album(aid: int, body: dict = Body(...)):
    """Who (besides its owner) sees this album: {"users": [ids]}."""
    with db.connect() as c:
        a = _album(c, aid)
        if a["owner"] != me() and not accounts.runs_it():
            raise HTTPException(403, "Only its owner can share this album")
        want = set(_ids(body, "users", what="account numbers"))
        valid = {r["id"] for r in c.execute(f"SELECT id FROM users WHERE id = ANY(%s) AND {accounts.live_sql()}", (list(want),))}
        uid = my_id()
        valid.discard(uid if uid is not None else -1)
        had = {r["user_id"] for r in c.execute("SELECT user_id FROM album_shares WHERE album_id = %s", (aid,))}
        if valid - had:                     # to stop sharing one needs no switch, nor to go on
            if a["smart"] is not None and "share" not in accounts.current()["rights"]:
                raise HTTPException(403, "Your account can't share. Ask the owner")
            accounts.need("share", *_paths(c, [r["item_id"] for r in c.execute("SELECT item_id FROM album_items WHERE album_id = %s AND added_by = %s", (aid, me()))]))
        with c.transaction():
            c.execute("DELETE FROM album_shares WHERE album_id = %s", (aid,))
            for u in sorted(valid):
                c.execute("INSERT INTO album_shares (album_id, user_id) VALUES (%s, %s)", (aid, u))
    return {"ok": True, "users": sorted(valid)}


def _album_item(c, aid: int, item_id: int) -> dict[str, Any]:
    """A file shown through an album the account may see (the album is the permission)."""
    a = _album(c, aid)
    if a["smart"] is None:
        sc, sp = _open_to(c, [aid])
        it = c.execute(f"""SELECT i.id, i.path, i.name, i.ext, i.mtime, i.kind, i.title, left(i.text_content, 6000) AS text
                           FROM {FILES} WHERE a.id = %s AND i.id = %s{sc}""", (aid, item_id, *sp)).fetchone()
    else:                                   # a smart album only ever shows what the account can see anyway
        it = c.execute("SELECT id, path, name, ext, mtime, kind, title, left(text_content, 6000) AS text FROM items WHERE id = %s",
                       (item_id,)).fetchone()
        if it:
            accounts.check_path(it["path"])
            sensitive.check_item(c, item_id)
    if not it:
        raise HTTPException(404, "not found")
    return dict(it)


@router.get("/api/albums/{aid}/thumb/{item_id}")
def album_thumb(aid: int, item_id: int, size: str = ""):
    with db.connect() as c:
        it = _album_item(c, aid, item_id)
    out = thumbs.get(it, thumbs.LARGE if size == "large" else thumbs.SIZE)
    if not out:
        raise HTTPException(404)
    return FileResponse(out, media_type=thumbs.media_type(out), headers={"Cache-Control": "private, max-age=604800"})


@router.get("/api/albums/{aid}/file/{item_id}")
def album_file(aid: int, item_id: int, request: Request, download: bool = False):
    import os
    from . import config
    with db.connect() as c:
        it = _album_item(c, aid, item_id)
    full = os.path.join(config.DATA_ROOT, it["path"])
    if not os.path.isfile(full):
        raise HTTPException(404)
    return delivery.file_reply(request, full, filename=it["name"], content_disposition_type="attachment" if download else delivery.shown(it["name"]),
                               headers={"X-Content-Type-Options": "nosniff"})


# ---------------------------------------------------------------- shared folders
@router.get("/api/shared")
def shared(request: Request):
    """What others shared with this account, and what this account shared."""
    uid = my_id()
    with db.connect() as c:
        names = _owner_names(c)
        to_me = [dict(r) for r in c.execute(
            "SELECT id, path, from_who, created_at FROM folder_shares WHERE user_id = %s ORDER BY path", (uid if uid is not None else -1,))]
        mine = [dict(r) for r in c.execute(
            """SELECT f.id, f.path, f.created_at, u.id AS user_id, coalesce(nullif(u.display, ''), u.name) AS user_name FROM folder_shares f JOIN users u ON u.id = f.user_id
               WHERE f.from_who = %s ORDER BY f.path, u.name""", (me(),))]
        to_me, mine = locked.named(c, request, to_me), locked.named(c, request, mine)
        users = [dict(r) for r in c.execute(f"SELECT id, coalesce(nullif(display, ''), name) AS name FROM users WHERE {accounts.live_sql()} ORDER BY name")
                 if r["id"] != uid]
    for r in to_me:
        r["shared_by"] = names.get(r.pop("from_who"), "Someone")
    albums = [a for a in list_albums() if not a["mine"]]
    return {"folders": to_me, "mine": mine, "albums": albums, "users": users}


@router.post("/api/shared/folders")
def share_folder(body: dict = Body(...)):
    """Share a folder with accounts: {"path", "users": [ids]}. Any folder you can see."""
    path = organize.safe_rel(body.get("path") or "", exact=True)
    if not path:
        raise HTTPException(400, "Pick a folder")
    accounts.check_whole(path)
    accounts.check_own(path)
    accounts.need("share", path)
    users = set(_ids(body, "users", what="account numbers"))
    uid = my_id()
    with db.connect() as c:
        if locked.is_locked(c, path):
            raise HTTPException(400, "Locked folders can't be shared")
        files.check_shared(c, path)
        valid = {r["id"] for r in c.execute(f"SELECT id FROM users WHERE id = ANY(%s) AND {accounts.live_sql()}", (list(users),))}
        valid.discard(uid if uid is not None else -1)
        for u in valid:         # what the owner has shared stays the owner's: it would end with the account of whoever shares it once more
            c.execute("""INSERT INTO folder_shares (path, user_id, from_who) VALUES (%s, %s, %s)
                         ON CONFLICT (path, user_id) DO UPDATE SET from_who = EXCLUDED.from_who
                         WHERE folder_shares.from_who <> 'owner'""", (path, u, me()))
    return {"ok": True, "shared_with": sorted(valid)}


@router.delete("/api/shared/folders/{sid}")
def unshare_folder(sid: int):
    with db.connect() as c:
        r = c.execute("SELECT path, from_who, user_id FROM folder_shares WHERE id = %s", (sid,)).fetchone()
        if not r:
            raise HTTPException(404, "not found")
        uid = my_id()
        if r["from_who"] != me() and not accounts.runs_it() and r["user_id"] != uid:
            raise HTTPException(403, "Only who shared it can stop sharing it")
        c.execute("DELETE FROM folder_shares WHERE id = %s", (sid,))
        # and what that account had passed on of it, back when it could
        c.execute("DELETE FROM folder_shares WHERE from_who = %s AND (path = %s OR starts_with(path, %s || '/'))", (f"user:{r['user_id']}", r["path"], r["path"]))
    return {"ok": True}


def shared_paths(conn, user_id: int) -> list[str]:
    return [r["path"] for r in conn.execute("SELECT path FROM folder_shares WHERE user_id = %s", (user_id,))]

