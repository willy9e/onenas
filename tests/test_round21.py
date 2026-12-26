"""0.21: system check, converting video on the graphics chip, PDF forms."""
import io
import os
import shutil
import stat
import subprocess

import pytest

from test_round20 import FF, NAS, _anon, _png, _put, _texts, cl  # noqa: F401  (cl is a fixture)


# ---------------------------------------------------------------- PDF forms
def _form(rotate=0, need=False):
    """A form with one of everything, made with reportlab."""
    from reportlab.pdfgen import canvas
    b = io.BytesIO()
    c = canvas.Canvas(b, pagesize=(612, 792))
    f = c.acroForm
    c.drawString(72, 720, "Rental application")
    f.textfield(name="applicant.name", tooltip="Full name", x=72, y=660, width=250, height=20, fontSize=0)
    f.textfield(name="notes", tooltip="Notes", x=72, y=540, width=250, height=80, fieldFlags="multiline", fontSize=10)
    f.textfield(name="ssn4", tooltip="Last 4", x=72, y=500, width=80, height=20, maxlen=4)
    f.checkbox(name="pets", tooltip="Has pets", x=72, y=470, size=16)
    f.radio(name="term", tooltip="Lease length", value="six", x=72, y=440, size=16)
    f.radio(name="term", tooltip="Lease length", value="twelve", x=120, y=440, size=16)
    f.choice(name="state", tooltip="State", value="NC", options=["NC", "SC", "VA"], x=72, y=400, width=80, height=20)
    c.showPage()
    c.drawString(72, 720, "Page two")
    c.showPage()
    c.save()
    import pikepdf
    p = pikepdf.open(io.BytesIO(b.getvalue()))
    if rotate:
        p.pages[0].obj.Rotate = rotate
    if need:
        p.Root.AcroForm.NeedAppearances = True
    out = io.BytesIO()
    p.save(out)
    return out.getvalue()


ANSWERS = {"applicant.name": "Pat O'Neil (Jr.)", "notes": "First line\nA much longer second line that has to be wrapped to fit inside its box", "ssn4": "6789", "pets": "Yes", "term": "twelve", "state": "VA"}


def test_form_is_listed_and_filled(cl):
    i = _put("R20/app.pdf", _form())
    assert cl.get(f"/api/pdf/{i}").json()["form"] == 6
    d = cl.get(f"/api/pdf/{i}/form").json()
    f = {x["name"]: x for x in d["fields"]}
    assert {k: v["kind"] for k, v in f.items()} == {"applicant.name": "text", "notes": "text", "ssn4": "text", "pets": "check", "term": "radio", "state": "choice"}
    assert f["applicant.name"]["label"] == "Full name" and f["notes"]["multiline"] and f["ssn4"]["max"] == 4 and [o[0] for o in f["state"]["options"]] == ["NC", "SC", "VA"]
    x, y, w, h = f["applicant.name"]["boxes"][0]["rect"]
    assert (x, y) == (pytest.approx(72 / 612, abs=.01), pytest.approx(112 / 792, abs=.01)) and w == pytest.approx(250 / 612, abs=.01)
    on = f["pets"]["boxes"][0]["on"]
    r = cl.post("/api/pdf/fill", json={"item": i, "values": {**ANSWERS, "pets": on}, "name": "done"}).json()
    assert r["path"] == "R20/done.pdf"
    again = {x["name"]: x["value"] for x in cl.get(f"/api/pdf/{r['id']}/form").json()["fields"]}
    assert again == {**ANSWERS, "pets": on}                                               # still a form, with the answers in it
    text = _texts("R20/done.pdf")[0]
    from onenas import pdf_tools
    im = pdf_tools._page_image(open(f"{NAS}/R20/done.pdf", "rb").read(), 0, 1224)
    ink = lambda x0, y0, x1, y1: sum(1 for p in im.crop((x0 * 2, y0 * 2, x1 * 2, y1 * 2)).convert("L").tobytes() if p < 90)
    assert ink(76, 116, 200, 130) > 150, text                                              # the name is drawn
    assert ink(74, 176, 300, 215) > 400
    assert {x["name"]: x["value"] for x in cl.get(f"/api/pdf/{i}/form").json()["fields"]}["applicant.name"] == ""      # the original is as it was


def test_locked_form_has_no_fields_and_keeps_its_answers(cl):
    i = _put("R20/app.pdf", _form())
    r = cl.post("/api/pdf/fill", json={"item": i, "values": ANSWERS | {"pets": ""}, "lock": True, "replace": True,
                                       "marks": [{"kind": "stamp", "page": 1, "image": _png((255, 0, 0, 255)), "x": .5, "y": .5, "w": .2, "h": .05}]}).json()
    assert r["path"] == "R20/app.pdf" and cl.get(f"/api/pdf/{i}").json()["form"] == 0
    t = _texts("R20/app.pdf")
    assert "Pat O'Neil (Jr.)" in t[0] and "wrapped" in t[0] and "6789" in t[0] and "VA" in t[0]
    from onenas import pdf_tools
    im = pdf_tools._page_image(open(f"{NAS}/R20/app.pdf", "rb").read(), 1, 600)
    assert im.getpixel((int(.6 * im.width), int(.525 * im.height)))[0] > 240 and im.getpixel((int(.6 * im.width), int(.525 * im.height)))[1] < 20
    assert len(cl.get(f"/api/items/{i}/versions").json()) == 1


@pytest.mark.parametrize("rotate", [90, 180, 270])
def test_form_boxes_on_a_turned_page(cl, rotate):
    """Where the page says a box is, is where its answer shows up."""
    i = _put("R20/turned.pdf", _form(rotate))
    d = cl.get(f"/api/pdf/{i}/form").json()
    x, y, w, h = {f["name"]: f for f in d["fields"]}["applicant.name"]["boxes"][0]["rect"]
    r = cl.post("/api/pdf/fill", json={"item": i, "values": {"applicant.name": "MMMMMMMMMMMMMMMMMMM"}, "name": "t"}).json()
    from onenas import pdf_tools
    before = pdf_tools._page_image(open(f"{NAS}/R20/turned.pdf", "rb").read(), 0, 1200)
    im = pdf_tools._page_image(open(f"{NAS}/{r['path']}", "rb").read(), 0, 1200)
    from PIL import ImageChops
    box = ImageChops.difference(before.convert("L"), im.convert("L")).point(lambda p: 255 if p > 60 else 0).getbbox()
    assert box, "nothing was drawn"
    assert box[0] >= x * im.width - 2 and box[1] >= y * im.height - 2 and box[2] <= (x + w) * im.width + 2 and box[3] <= (y + h) * im.height + 2


def test_form_says_no_to_wrong_answers_and_draws_other_alphabets(cl):
    i = _put("R20/app.pdf", _form(need=True))
    go = lambda v: cl.post("/api/pdf/fill", json={"item": i, "values": v, "name": "x"})
    assert go({"state": "TX"}).status_code == 400 and go({"term": "ninety"}).status_code == 400 and go({"ssn4": "12345"}).status_code == 400
    r = go({"applicant.name": "Žofia Őry", "not there": "x"})
    assert r.status_code == 200
    from onenas import pdf_tools
    raw = open(f"{NAS}/{r.json()['path']}", "rb").read()
    im = pdf_tools._page_image(raw, 0, 1224)
    assert sum(1 for p in im.crop((152, 232, 400, 262)).convert("L").tobytes() if p < 90) > 100
    import pikepdf
    with pikepdf.open(io.BytesIO(raw)) as p:
        assert "/NeedAppearances" not in p.Root.AcroForm
    assert cl.get(f"/api/pdf/{_put('R20/p.jpg', b'x')}/form").status_code == 400


def test_a_viewer_cant_fill_forms_or_run_the_check(cl):
    cl.post("/api/accounts", json={"name": "Sam", "role": "viewer", "password": "Another-Strong-Pass-88", "folders": []})
    s = _anon()
    s.post("/api/login", json={"name": "Sam", "password": "Another-Strong-Pass-88"})
    i = _put("R20/app.pdf", _form())
    assert s.get(f"/api/pdf/{i}/form").status_code == 200 and s.post("/api/pdf/fill", json={"item": i, "values": {}}).status_code == 403
    assert s.get("/api/selfcheck").status_code == 403 and s.post("/api/selfcheck/files").status_code == 403


# ---------------------------------------------------------------- the graphics chip
@pytest.fixture()
def chip(tmp_path, monkeypatch):
    """An ffmpeg that says it can use a graphics chip. FAIL_WITH: a word that makes it give up."""
    from onenas import player
    if not FF:
        pytest.skip("no ffmpeg here")
    p = tmp_path / "bin" / "ffmpeg"
    p.parent.mkdir()
    p.write_text(f"""#!/bin/sh
echo "$@" >> {tmp_path}/calls
case "$*" in
  *h264_vaapi*)
    if [ -f {tmp_path}/fail ] && echo "$*" | grep -q "$(cat {tmp_path}/fail)"; then echo "No VA display" >&2; exit 1; fi
    for a in "$@"; do last="$a"; done
    case "$last" in *list.m3u8) echo "#EXTM3U" > "$last" ;; esac ;;
  *) exec {FF} "$@" ;;
esac
""")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{p.parent}:{os.environ['PATH']}")
    dri = tmp_path / "dri"
    dri.mkdir()
    (dri / "renderD128").write_text("")
    monkeypatch.setattr(player, "DRI", str(dri))
    player._hw.clear()
    player._hw_bad.clear()
    yield tmp_path
    player._hw.clear()
    player._hw_bad.clear()


def _clip(name, *args):
    os.makedirs(f"{NAS}/Movies", exist_ok=True)
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x240:d=6:r=24", *args, f"{NAS}/Movies/{name}"], check=True, timeout=60)
    with open(f"{NAS}/Movies/{name}", "rb") as f:
        return _put(f"Movies/{name}", f.read())


def test_chip_is_used_and_the_processor_takes_over(cl, chip):
    from onenas import player
    i = _clip("Old (1999).avi", "-c:v", "mpeg4")
    assert player.hw()["state"] == "ok" and player.hw()["mode"] == "vbr" and cl.get(f"/api/play/{i}").json()["most"] == 2160
    s = cl.post(f"/api/play/{i}/start", json={"at": 0}).json()
    assert s["how"] == "convert" and "h264_vaapi" in (chip / "calls").read_text().splitlines()[-1] and "scale_vaapi" in (chip / "calls").read_text()
    cl.post(f"/api/play/s/{s['session']}", json={"stop": True})
    (chip / "fail").write_text("scale_vaapi")                       # this kind of video doesn't work on it
    s = cl.post(f"/api/play/{i}/start", json={"at": 0})
    assert s.status_code == 200 and "libx264" in (chip / "calls").read_text().splitlines()[-1]
    n = len((chip / "calls").read_text().splitlines())
    cl.post(f"/api/play/{i}/start", json={"at": 2})
    assert len((chip / "calls").read_text().splitlines()) == n + 1   # it isn't tried again for this kind
    for sid in list(player._sessions):
        cl.post(f"/api/play/s/{sid}", json={"stop": True})


def test_chip_settings_are_tried_in_turn_and_can_be_off(chip, monkeypatch):
    from onenas import config, player
    (chip / "fail").write_text("rc_mode VBR")
    assert player.hw(fresh=True)["mode"] == "cqp"
    (chip / "fail").write_text("vaapi")
    h = player.hw(fresh=True)
    assert h["state"] == "failed" and "No VA display" in h["said"] and player.most() == 1080
    shutil.rmtree(player.DRI)
    assert player.hw(fresh=True)["state"] == "none"
    monkeypatch.setattr(config, "VIDEO_HW", False)
    assert player.hw()["state"] == "off"


def test_hdr_colors_are_fitted_to_ordinary_screens(chip):
    from onenas import player
    v = {"index": 0, "codec_type": "video", "codec_name": "hevc", "pix_fmt": "yuv420p10le", "height": 2160, "color_transfer": "smpte2084"}
    plans, how, _ = player._plans("/x.mkv", 5, 0, None, {"streams": [v]})
    vf = [p["args"][p["args"].index("-vf") + 1] for p in plans]
    assert how == "convert" and "tonemap_vaapi" in vf[0] and "h=2160" in vf[0] and "hwdownload" in vf[1] and vf[2].startswith("scale=-2:1080,zscale") and "tonemap=hable" in vf[2]
    plans, _, _ = player._plans("/x.mkv", 5, 720, None, {"streams": [{**v, "color_transfer": "bt709"}]})
    assert ["tonemap" in str(p["args"]) for p in plans] == [False, False]


@pytest.mark.skipif(not FF, reason="no ffmpeg here")
def test_hdr_on_the_processor_really_runs(tmp_path):
    from onenas import player
    out = tmp_path / "o.png"
    r = subprocess.run([FF, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:d=0.1,format=yuv420p10le,setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc",
                        "-vf", f"scale=-2:240,{player._TONEMAP},format=yuv420p", "-frames:v", "1", str(out)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and out.exists(), r.stderr


@pytest.mark.skipif(not FF, reason="no ffmpeg here")
def test_speed_test_measures_the_processor(monkeypatch):
    from onenas import player
    monkeypatch.setattr(player, "DRI", "/nonexistent")
    player._hw.clear()
    s = player.speed_test()
    assert s["cpu"] and s["cpu"] > 0 and s["chip"] is None


# ---------------------------------------------------------------- the system check
def test_every_check_runs_and_is_remembered(cl, monkeypatch):
    from onenas import player, selfcheck
    monkeypatch.setattr(player, "speed_test", lambda: {"cpu": 3.0, "chip": None})
    monkeypatch.setattr(player, "DRI", "/nonexistent")
    from onenas import config
    monkeypatch.setattr(config, "IMMICH_URL", "")
    player._hw.clear()
    d = cl.get("/api/selfcheck").json()
    assert all(c["state"] is None for c in d["checks"])
    got = {c["key"]: cl.post(f"/api/selfcheck/{c['key']}").json() for c in d["checks"]}
    assert set(got) == set(selfcheck.CHECKS) and all(g["state"] in ("ok", "warn", "fail", "off") and g["said"] for g in got.values())
    assert not [g for g in got.values() if "itself stopped" in g["said"]], got
    assert got["files"]["state"] == "ok" and got["database"]["state"] == "ok" and got["workers"]["state"] == "fail" and got["immich"]["state"] == "off" and got["video"]["state"] == "ok"
    assert not [n for n in os.listdir(NAS) if n.startswith(".onenas-check")]
    again = {c["key"]: c for c in cl.get("/api/selfcheck").json()["checks"]}
    assert again["files"]["said"] == got["files"]["said"] and again["files"]["at"]
    assert cl.post("/api/selfcheck/nope").status_code == 404


def test_ai_check_says_whats_wrong(cl, monkeypatch):
    import requests
    from conftest import add_addons
    add_addons(("ai",))
    from addon_ai import check
    from onenas import config, meaning, targets
    monkeypatch.setattr(config, "OLLAMA_URL", "http://user:secret@192.168.1.9:11434")
    monkeypatch.setattr(config, "OLLAMA_MODEL", "gemma4:26b"); monkeypatch.setattr(config, "EMBED_MODEL", "nomic-embed-text"); monkeypatch.setattr(config, "VISION_MODEL", "")
    monkeypatch.setattr(targets, "check", lambda *a, **k: None)

    monkeypatch.setattr(meaning, "ready", lambda: False)

    def down(*a, **k):
        raise requests.ConnectionError("http://user:secret@192.168.1.9")
    monkeypatch.setattr(check.requests, "get", down)
    r = check.check()
    assert r["state"] == "fail" and "192.168.1.9:11434" in r["said"] and "secret" not in str(r) and r["link"] == "#/ai"

    class R:
        ok = True
        def __init__(self, d): self.d = d
        def raise_for_status(self): pass
        def json(self): return self.d
    monkeypatch.setattr(check.requests, "get", lambda *a, **k: R({"models": [{"name": "gemma4:26b"}]}))
    assert "nomic-embed-text" in check.check()["said"]
    monkeypatch.setattr(check.requests, "get", lambda *a, **k: R({"models": [{"name": "gemma4:26b"}, {"name": "nomic-embed-text:latest"}]}))
    monkeypatch.setattr(check.requests, "post", lambda *a, **k: R({"response": "ready"}))
    monkeypatch.setattr(check, "test_embed", lambda b: {"ok": True})
    assert check.check()["state"] == "ok"


def test_video_check_explains_a_chip_it_cant_use(monkeypatch):
    from onenas import player, selfcheck
    monkeypatch.setattr(player, "speed_test", lambda: {"cpu": 0.7, "chip": None})
    monkeypatch.setattr(player, "hw", lambda fresh=False: {"state": "denied", "device": "/dev/dri/renderD128", "mode": None, "said": "group 105"})
    r = selfcheck.video()
    assert r["state"] == "warn" and "RENDER_GID=105" in r["fix"] and "720p" in r["fix"]
