"""0.21.3: Tika 4, and files that wait instead of failing while it restarts."""
import json
import os
import time

import pytest
import requests

from conftest import ROOT
from test_round20 import NAS, _put, cl  # noqa: F401  (cl is a fixture)


class R:
    def __init__(self, code=200, docs=None, text=""):
        self.status_code, self._d, self.text, self.ok = code, docs, text, code < 400

    def json(self): return self._d

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


@pytest.fixture()
def asked(monkeypatch, tmp_path):
    from onenas import extract
    answers, n = [], []

    def ask(path, ocr):
        n.append(ocr)
        a = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(a, Exception):
            raise a
        return a
    monkeypatch.setattr(extract, "_ask_tika", ask)
    monkeypatch.setattr(extract.time, "sleep", lambda s: None)
    return extract, answers, n


def test_old_and_new_names_give_the_same_details(asked):
    extract, answers, _ = asked
    answers.append(R(docs=[{"Content-Type": "image/jpeg", "tk:content": "hello", "tk:parsed-by": "x", "img:Exif IFD0:Model": "iPhone 15", "geo:lat": "35.1",
                            "img:File Name": "apache-tika-1.tmp", "zip:integrity-check-result": "PASS"}]))
    new = extract.tika("x")
    answers[0] = R(docs=[{"Content-Type": "image/jpeg", "X-TIKA:content": "hello", "X-TIKA:Parsed-By": "x", "Exif IFD0:Model": "iPhone 15", "geo:lat": "35.1", "File Name": "a.tmp"}])
    assert extract.tika("x") == new == ("hello", {"Content-Type": "image/jpeg", "Exif IFD0:Model": "iPhone 15", "geo:lat": "35.1"}, "image/jpeg")


def test_what_a_cut_short_archive_says(asked, tmp_path):
    from onenas import formats
    extract, answers, _ = asked
    answers.append(R(docs=[{"tk:content": "", "tk:exception:write-limit-reached": "true"}, {"tk:content": "one"}, {"tk:content": "two"}]))
    for ext, messages in ((".mbox", 5), (".pst", None)):
        p = tmp_path / f"mail{ext}"
        p.write_bytes(b"\n".join(b"From a@b Mon\nSubject: %d\n\n>From here on, fine.\n" % i for i in range(5)))
        out = extract._work({"path": str(p), "ext": ext, "size": p.stat().st_size})
        assert out["meta"].get("Messages") == messages and "two" in out["text"] and "_parts" not in out["meta"]
    answers[0] = R(docs=[{"X-TIKA:content": ""}, {"X-TIKA:content": "one"}, {"X-TIKA:content": "two"}])
    assert extract._work({"path": str(p), "ext": ".pst", "size": 9})["meta"]["Messages"] == 2
    # counted in pieces: marks that sit across two of them
    p.write_bytes(b"From a\r\n\r\n" + b"x" * (8 * 1024 * 1024 - 14) + b"\r\n\r\nFrom b\r\n\r\nFrom c")
    assert formats.count_messages(p) == 3


def test_waits_for_a_tika_thats_restarting_or_busy(asked):
    extract, answers, n = asked
    answers += [requests.ConnectionError("refused"), R(429), R(429), R(docs=[{"tk:content": "here"}])]
    assert extract.tika("x")[0] == "here" and len(n) == 4
    answers[:] = [R(503, text='{"status":"OOM"}')]
    with pytest.raises(RuntimeError, match="gave up on it.*OOM"):
        extract.tika("x")
    answers[:] = [R(413)]
    with pytest.raises(RuntimeError, match="too big"):
        extract.tika("x")


def test_files_wait_while_tika_is_away(cl, monkeypatch):
    from onenas import db, extract
    monkeypatch.setattr(extract, "WAIT", -1)
    i = _put("R20/later.txt", b"read me later, please")
    j = _put("R20/other.txt", b"me too")
    up = {"on": False}
    real = extract._ask_tika
    monkeypatch.setattr(extract, "tika_up", lambda: up["on"])
    monkeypatch.setattr(extract, "_ask_tika", lambda p, ocr: real(p, ocr) if up["on"] else (_ for _ in ()).throw(requests.ConnectionError("refused")))
    with db.connect() as c:
        c.execute("DELETE FROM items WHERE NOT id = ANY(%s)", ([i, j],))
        c.execute("UPDATE items SET status = 'new', error = NULL, text_content = NULL")
        assert extract.process_batch(c) == 2 and extract.process_batch(c) == 0            # tried once, then left alone
        assert {r["status"] for r in c.execute("SELECT status FROM items")} == {"new"}
        up["on"] = True
        assert extract.process_batch(c) == 2
        assert "read me later" in c.execute("SELECT text_content AS t FROM items WHERE id = %s", (i,)).fetchone()["t"]
        # ones an earlier version gave up on for the same reason
        c.execute("UPDATE items SET status = 'error', error = %s WHERE id = %s", ("extract: HTTPConnectionPool(host='tika', port=9998): Max retries exceeded", i))
        c.execute("UPDATE items SET status = 'error', error = 'extract: not a PDF' WHERE id = %s", (j,))
        assert extract.retry_unread(c) == 1
        assert c.execute("SELECT status FROM items WHERE id = %s", (j,)).fetchone()["status"] == "error"


def test_a_big_file_is_sent_without_reading_it_into_memory(tmp_path):
    from onenas import extract
    p = tmp_path / "f"
    p.write_bytes(b"x" * 100_000)
    with open(p, "rb") as f:
        form = extract._Form(f, 100_000, extract.NO_OCR)
        out = b""
        while chunk := form.read(8192):
            assert len(chunk) <= 8192
            out += chunk
    assert len(out) == len(form) and b'"skipOcr": true' in out and out.endswith(b"--\r\n")


def test_tikas_settings_file():
    from onenas import config
    d = json.load(open(os.path.join(ROOT, "tika", "tika-config.json")))
    assert d["server"]["allowPerRequestConfig"] is True and "legacy-key-migration-filter" in d["parse-context"]
    assert d["parse-context"]["output-limits"]["writeLimit"] > config.MAX_TEXT_CHARS
    compose = open(os.path.join(ROOT, "docker-compose.yml")).read()
    tika = compose[compose.index("  tika:"):compose.index("  worker:")]
    assert "ports:" not in tika and "attachment-max-size=-1" in tika and "tika-config.json:ro" in tika          # settings per request: only OneNAS's containers can reach it
    assert time.time() > 0 and os.path.isdir(NAS)
