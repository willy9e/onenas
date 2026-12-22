"""How long OneNAS's busiest pages take with a big library.

Fills a throwaway database with N made-up files (photos, documents, music, videos across years
and folders), then times each main reply. Used by hand to find slow spots, and by CI (with a
smaller N and loose limits) so a later change can't quietly make a page slow.

  ONENAS_TESTS=1 DATABASE_URL=... python tests/bench.py [N] [--explain] [--check]
"""
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))

from conftest import client, reset_db  # noqa: E402

PAGES = [
    ("home counts", "/api/stats"),
    ("sidebar", "/api/sidebar"),
    ("search: word", "/api/search?q=invoice"),
    ("search: two words", "/api/search?q=duke%20energy"),
    ("search: everything, newest", "/api/search?sort=new"),
    ("search: photos 2021", "/api/search?kind=image&year=2021"),
    ("filters", "/api/facets?q=invoice"),
    ("suggestions while typing", "/api/suggest?q=inv"),
    ("browse: top", "/api/browse?path="),
    ("browse: big folder", "/api/browse?path=Photos/2021/06"),
    ("photos: NAS timeline", "/api/photos/nas"),
    ("photos: timeline page 5", "/api/photos/nas?page=5"),
    ("map pins", "/api/map/points"),
    ("deadlines", "/api/deadlines"),
    ("review", "/api/suggestions"),
    ("duplicates", "/api/duplicates"),
    ("analytics", "/api/analytics"),
    ("music: albums", "/api/music/albums"),
    ("changes this week", "/api/changes"),
    ("clean-up plan", "/api/cleanup"),
    ("tasks", "/api/tasks"),
    ("sidebar: running now", "/api/tasks/now"),
    ("library: front", "/api/library"),
    ("library: movies", "/api/library/movies/list"),
    ("photos that look like…", "/api/pictures/search?q=beach"),
    ("automations", "/api/automations"),
]

# Loose ceilings for CI (milliseconds, at CI's 20,000 files): catches a page that got 10× slower
CEILING_MS = 1500

SEED = """
INSERT INTO items (path, name, ext, size, mtime, hash, mime, summary, category, tags, status, text_content,
                   meta, doc_type, correspondent, amount, doc_date, expires, added_at, changed_at, phash, px)
SELECT p, split_part(p, '/', -1), e, (abs(hashtext(p)) %% 9000000) + 1000, d, md5(p), m,
       CASE WHEN e IN ('pdf', 'docx') THEN 'Statement from ' || c || ' for ' || to_char(d, 'Mon YYYY') END,
       CASE WHEN e IN ('pdf', 'docx') THEN (ARRAY['Bills','Taxes','Medical','Insurance','Receipts'])[1 + g %% 5]
            WHEN e IN ('jpg', 'heic') THEN 'Photos' END,
       CASE WHEN g %% 7 = 0 THEN ARRAY['family','beach'] WHEN g %% 11 = 0 THEN ARRAY['receipt'] ELSE '{}' END,
       'done',
       CASE WHEN e = 'pdf' THEN 'Invoice ' || g || ' ' || c || ' account balance due amount paid electricity water service' END,
       CASE WHEN e IN ('jpg', 'heic') AND g %% 3 = 0
            THEN jsonb_build_object('lat', 35 + (g %% 100) / 50.0, 'lon', -79 + (g %% 90) / 45.0, 'taken', d)
            WHEN e = 'mp3' THEN jsonb_build_object('artist', 'Artist ' || (g %% 300), 'album', 'Album ' || (g %% 900), 'title', 'Track ' || g)
            ELSE '{}'::jsonb END,
       CASE WHEN e = 'pdf' THEN 'invoice' END,
       CASE WHEN e = 'pdf' THEN c END,
       CASE WHEN e = 'pdf' THEN (g %% 500) + 0.99 END,
       CASE WHEN e = 'pdf' THEN d::date END,
       CASE WHEN e = 'pdf' AND g %% 50 = 0 THEN (now() + ((g %% 120) || ' days')::interval)::date END,
       d, d,
       CASE WHEN e IN ('jpg', 'heic') THEN (hashtext(p)::bigint << 20) # g END,
       CASE WHEN e IN ('jpg', 'heic') THEN 12000000 END
FROM (
  SELECT g, d, c, e, m,
         CASE WHEN e IN ('jpg', 'heic') THEN 'Photos/' || to_char(d, 'YYYY/MM') || '/IMG_' || g || '.' || e
              WHEN e = 'mp4' THEN 'Videos/' || to_char(d, 'YYYY') || '/VID_' || g || '.mp4'
              WHEN e = 'mp3' THEN 'Music/Artist ' || (g %% 300) || '/Album ' || (g %% 900) || '/' || g || '.mp3'
              ELSE 'Documents/' || c || '/' || to_char(d, 'YYYY') || '/' || c || ' statement ' || g || '.' || e END AS p
  FROM (
    SELECT g, now() - ((g * 7919) %% 3650 || ' days')::interval - ((g %% 86400) || ' seconds')::interval AS d,
           (ARRAY['Duke Energy','Verizon','USAA','Chase','Amazon','City Water','Spectrum','Allstate'])[1 + g %% 8] AS c,
           (ARRAY['jpg','jpg','jpg','heic','jpg','pdf','pdf','docx','mp3','mp4','jpg','xlsx'])[1 + g %% 12] AS e,
           (ARRAY['image/jpeg','image/jpeg','image/jpeg','image/heic','image/jpeg','application/pdf','application/pdf',
                  'application/vnd.openxmlformats-officedocument.wordprocessingml.document','audio/mpeg','video/mp4',
                  'image/jpeg','application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'])[1 + g %% 12] AS m
    FROM generate_series(1, %s) g
  ) s
) t
ON CONFLICT (path) DO NOTHING
"""


def seed(n: int) -> None:
    from onenas import db
    with db.connect() as c:
        c.execute(SEED, (n,))
        c.execute("UPDATE items SET hash = md5('dup' || (id % 200)) WHERE id % 97 = 0")   # some exact copies
        # a library, and photos that have been learned (made-up numbers; at most 20,000, they're slow to add)
        c.execute("""UPDATE items SET path = 'Movies/' || name, name = name WHERE ext = 'mp4' OR ext = '.mp4'""")
        c.execute("""INSERT INTO library (item_id, kind, path, mtime, title, grp, year) SELECT id, 'movie', path, mtime, name, name, 2000 + id % 25
                     FROM items WHERE path LIKE 'Movies/%'""")
        c.execute("""INSERT INTO image_vectors (item_id, embedding, mtime)
                     SELECT g.id, array_agg(random() - .5)::vector, max(g.mtime)
                     FROM (SELECT id, mtime FROM items WHERE kind = 'image' ORDER BY id LIMIT 20000) g, generate_series(1, 512) GROUP BY g.id""")
        c.execute("ANALYZE")


def run(n: int, explain: bool = False, check: bool = False) -> int:
    reset_db()
    cl = client(extras=())
    from onenas import config, pictures
    config.PICTURE_SEARCH = True
    pictures.ready = lambda: True                      # the searching is timed, not the model
    pictures.text_vector = lambda q: [1.0 if i % 7 == 0 else 0.01 for i in range(512)]
    t = time.perf_counter()
    seed(n)
    print(f"seeded {n:,} files in {time.perf_counter() - t:.1f}s")
    slow = []
    for label, url in PAGES:
        cl.get(url)                                    # warm (first query plans, caches)
        times = []
        for _ in range(3):
            t = time.perf_counter()
            r = cl.get(url)
            times.append((time.perf_counter() - t) * 1000)
        ms = statistics.median(times)
        flag = "" if r.status_code == 200 else f"  (HTTP {r.status_code})"
        print(f"{ms:8.0f} ms  {label:30} {url}{flag}")
        if r.status_code != 200 or ms > CEILING_MS:
            slow.append(f"{label}: {ms:.0f} ms, HTTP {r.status_code}")
    if explain:
        from onenas import db
        with db.connect() as c:
            for row in c.execute("SELECT calls, round(mean_exec_time) ms, left(query, 160) FROM pg_stat_statements "
                                 "ORDER BY mean_exec_time DESC LIMIT 15").fetchall():
                print(row)
    if check and slow:
        print("TOO SLOW:\n  " + "\n  ".join(slow))
        return 1
    return 0


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    sys.exit(run(int(args[0]) if args else 200_000, "--explain" in sys.argv, "--check" in sys.argv))
