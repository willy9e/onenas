"""Document types: the list, what a model's answer is taken for, and who gets the last word on "other"."""
from conftest import client, reset_db


def test_the_list_holds_together():
    from onenas import config, doctypes, facts
    assert len(doctypes.DOC_TYPES) == len(set(doctypes.DOC_TYPES)) == 62 and doctypes.DOC_TYPES[-1] == "other"
    assert config.DOC_TYPES is doctypes.DOC_TYPES
    assert not set(doctypes.ALSO.values()) - set(doctypes.DOC_TYPES) and not set(doctypes.ALSO) & set(doctypes.DOC_TYPES)
    assert doctypes.VAGUE <= set(doctypes.DOC_TYPES)
    found = {t for t, _, _ in facts.TYPES}
    assert found <= set(facts.SAY) and found <= set(doctypes.DOC_TYPES)
    assert not any("," in t for t in doctypes.DOC_TYPES)          # filters take several with commas between them


def test_what_a_model_says_is_taken_for_a_type():
    from onenas import doctypes
    said = {"Business Filing": "business filing", "business_filing": "business filing", "Quiz": "school", "receipts": "receipt", "policies": "policies", "pay stub": "payroll",
            "business": "business record", "something else": "other", "": None, None: None, "null": None, "other": "other"}
    assert {k: doctypes.named(k) for k in said} == said


def test_the_rules_have_a_turn_when_the_ai_says_other():
    from onenas import reading
    assert reading._filled({"doc_type": "other"}, {"doc_type": "tax"})["doc_type"] == "tax"
    assert reading._filled({"doc_type": None}, {"doc_type": "tax"})["doc_type"] == "tax"
    assert reading._filled({"doc_type": "school"}, {"doc_type": "tax"})["doc_type"] == "school"
    assert reading._filled({"doc_type": None}, {"doc_type": "other"})["doc_type"] is None


def test_rules_tell_the_new_types():
    from onenas import facts
    for text, want in (("State of North Carolina\nLimited Liability Company\nARTICLES OF ORGANIZATION\nof Blue Heron Rentals, LLC, filed 9/12/2025", "business filing"),
                       ("LAST WILL AND TESTAMENT OF ROSE WHITFIELD\nI revoke all prior wills and codicils.", "estate"),
                       ("Brightwater Analytics\nPay period 10/16/2026 - 10/31/2026\nGross pay 4,000.00\nNet pay 2,844.76", "payroll"),
                       ("Lakeside Retirement Services\nRetirement plan quarterly statement\nClosing value $62,871.09", "investment"),
                       ("CERTIFICATE OF LIVE BIRTH\nChild: Avery Whitfield\nPlace: Gaston County", "vital record"),
                       ("Division of Motor Vehicles\nCERTIFICATE OF TITLE\n2022 BMW X5", "vehicle")):
        assert facts.read({"name": "scan.pdf", "kind": "pdf", "text_content": text})["doc_type"] == want, want


def test_photos_keep_their_names_and_vague_types_stay_out_of_names():
    from onenas import tidy
    pic = {"name": "IMG_2231.jpg", "path": "Trip/IMG_2231.jpg", "kind": "image"}
    assert not tidy.wanted({**pic, "doc_type": "photo"}) and tidy.wanted({**pic, "doc_type": "receipt"})
    d = {"name": "scan.pdf", "doc_date": "2026-03-04", "correspondent": None, "title": "Garden plot application"}
    assert tidy.tidy_name({**d, "doc_type": "form"}) == "2026-03 Garden plot application.pdf"


def test_only_unsorted_files_are_sorted_again_and_only_when_asked():
    from onenas import db
    reset_db()
    c = client()
    with db.connect() as n:
        for name, typ, locked in (("a.pdf", "other", False), ("b.jpg", "other", False), ("c.pdf", "other", True), ("d.pdf", "tax", False)):
            n.execute("INSERT INTO items (path, name, ext, status, doc_type, locked) VALUES (%s, %s, %s, 'done', %s, %s)",
                      (f"T/{name}", name, name[1:], typ, locked))
        n.commit()
    assert c.get("/api/stats").json()["uncategorized"] == 2
    cfg = c.get("/api/config").json()
    assert [t for g in cfg["doc_type_groups"] for t in g["types"]] + ["other"] == cfg["doc_types"]
    assert c.post("/api/reprocess", json={"scope": "uncategorized"}).json() == {"queued": 2}
    with db.connect() as n:
        assert {r["name"]: r["status"] for r in n.execute("SELECT name, status FROM items")} == {"a.pdf": "extracted", "b.jpg": "extracted", "c.pdf": "done", "d.pdf": "done"}
