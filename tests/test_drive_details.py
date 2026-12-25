"""A drive's full report: what its warnings mean, its readings over time, every SMART reading,
its self-tests, and asking for a short self-test."""
import json
import os
from datetime import date, timedelta

import pytest

from conftest import client, reset_db

HDD = {"device": {"name": "/dev/sda", "type": "sat", "protocol": "ATA"}, "model_name": "TOSHIBA MQ01ABC100", "model_family": "Toshiba 2.5\" HDD",
       "serial_number": "Z5ABC167T", "firmware_version": "AM001J", "rotation_rate": 5400, "logical_block_size": 512, "physical_block_size": 4096,
       "user_capacity": {"bytes": 1000204886016}, "form_factor": {"name": "2.5 inches"}, "interface_speed": {"current": {"string": "3.0 Gb/s"}},
       "smart_status": {"passed": True}, "temperature": {"current": 35, "lifetime_min": 15, "lifetime_max": 52},
       "power_on_time": {"hours": 8736}, "power_cycle_count": 1210,
       "ata_smart_attributes": {"table": [
           {"id": 1, "name": "Raw_Read_Error_Rate", "value": 100, "worst": 100, "thresh": 50, "raw": {"value": 0, "string": "0"}},
           {"id": 5, "name": "Reallocated_Sector_Ct", "value": 100, "worst": 100, "thresh": 50, "raw": {"value": 64, "string": "64"}},
           {"id": 197, "name": "Current_Pending_Sector", "value": 100, "worst": 100, "thresh": 0, "raw": {"value": 0, "string": "0"}},
           {"id": 241, "name": "Total_LBAs_Written", "value": 100, "worst": 100, "thresh": 0, "raw": {"value": 2000000000, "string": "2000000000"}}]},
       "ata_smart_self_test_log": {"standard": {"table": [{"type": {"string": "Short offline"}, "status": {"string": "Completed without error", "passed": True}, "lifetime_hours": 8700}]}},
       "ata_smart_error_log": {"summary": {"count": 0}}}
NVME = {"device": {"name": "/dev/nvme0", "type": "nvme", "protocol": "NVMe"}, "model_name": "AirDisk 128GB SSD", "serial_number": "AD1103",
        "smart_status": {"passed": True}, "temperature": {"current": 37}, "power_on_time": {"hours": 72},
        "nvme_smart_health_information_log": {"critical_warning": 0, "temperature": 37, "available_spare": 100, "available_spare_threshold": 10,
                                               "percentage_used": 0, "data_units_written": 2000, "power_cycles": 9, "unsafe_shutdowns": 2,
                                               "media_errors": 0, "num_err_log_entries": 0}}


@pytest.fixture()
def drives(tmp_path, monkeypatch):
    reset_db()
    from onenas import health
    monkeypatch.setattr(health, "STATE_DIR", str(tmp_path))
    smart = tmp_path / "smart"
    (smart / "prev").mkdir(parents=True)
    (smart / "1.json").write_text(json.dumps(HDD))
    (smart / "2.json").write_text(json.dumps(NVME))
    (smart / "prev" / "1.json").write_text(json.dumps({**HDD, "ata_smart_attributes": {"table": [{"id": 5, "raw": {"value": 60}}]}}))
    (smart / "checked").write_text("2026-12-21T20:14:59Z")
    (tmp_path / "health-alive").write_text(str(int(__import__("time").time())))
    return client(addons=()), tmp_path


def test_drive_report(drives):
    cl, st = drives
    lst = cl.get("/api/drives").json()["drives"]
    assert [d["key"] for d in lst] == ["Z5ABC167T", "AD1103"] and lst[0]["status"] == "warn"
    d = cl.get("/api/drives/Z5ABC167T").json()
    assert d["name"] == "TOSHIBA MQ01ABC100" and "backed up" in d["advice"]
    facts = {f["label"]: f["value"] for f in d["facts"]}
    assert facts["Kind"] == "Hard drive (5,400 rpm)" and facts["Serial number"] == "Z5ABC167T" and facts["Sector size"] == "512 / 4096 bytes"
    assert d["readings"]["reallocated"] == 64 and d["readings"]["written"] == 2000000000 * 512 and d["previous"]["reallocated"] == 60
    assert d["temp_min"] == 15 and d["temp_max"] == 52 and d["power_cycles"] == 1210
    assert [i["name"] for i in d["issues"]] == ["Reallocated sectors"] and d["issues"][0]["was"] == "60" and "spare" in d["issues"][0]["what"]
    assert [a["id"] for a in d["attributes"] if a["watch"]] == [5]
    assert d["tests"] == [{"kind": "Short offline", "result": "Completed without error", "passed": True, "hours": 8700}]
    n = cl.get("/api/drives/AD1103").json()
    assert n["readings"]["written"] == 2000 * 512000 and n["unsafe_shutdowns"] == 2 and n["issues"] == [] and "Nothing to do" in n["advice"]
    assert any(x["name"] == "Data units written" for x in n["nvme"]) and dict((f["label"], f["value"]) for f in n["facts"])["Kind"] == "NVMe SSD"
    assert cl.get("/api/drives/nope").status_code == 404 and cl.get("/api/drives/bad..key").status_code in (400, 404)


def test_usb_drives_are_told_apart(drives, monkeypatch):
    cl, st = drives
    from onenas import health, storage
    monkeypatch.setattr(storage, "STATE_DIR", str(st))
    # no list of the NAS's devices yet: nothing is claimed about a drive that could be either
    assert [d["usb"] for d in cl.get("/api/drives").json()["drives"]] == [None, False]
    usb = {**HDD, "device": {"name": "/dev/sdb", "type": "sat", "protocol": "ATA"}, "model_name": "WDC WD40NMZW", "serial_number": "WD-WX1"}
    (st / "smart" / "3.json").write_text(json.dumps(usb))
    (st / "storage").mkdir()
    # the names moved since the drives were read: the serial number decides; one without a serial goes by its name
    (st / "storage" / "lsblk.json").write_text(json.dumps({"blockdevices": [
        {"name": "sda", "kname": "sda", "type": "disk", "tran": "usb", "serial": "WD-WX1"},
        {"name": "sdb", "kname": "sdb", "type": "disk", "tran": "sata", "serial": "Z5ABC167T"},
        {"name": "sdc", "kname": "sdc", "type": "disk", "tran": "usb", "serial": None},
        {"name": "nvme0n1", "kname": "nvme0n1", "type": "disk", "tran": "nvme", "serial": "AD1103"}]}))
    assert {d["key"]: d["usb"] for d in cl.get("/api/drives").json()["drives"]} == {"Z5ABC167T": False, "AD1103": False, "WD-WX1": True}
    assert health.by_usb({"device": {"name": "/dev/sdc", "type": "sat"}, "serial_number": "OTHER"}, health._usb()) is True
    assert health.by_usb({"device": {"name": "/dev/sdx", "type": "sntasmedia"}}, {}) is True
    where = lambda k: {f["label"]: f["value"] for f in cl.get(f"/api/drives/{k}").json()["facts"]}["Where"]
    assert where("WD-WX1") == "Connected by USB" and where("Z5ABC167T") == "Inside the NAS"


def test_history_and_self_test(drives):
    cl, st = drives
    from onenas import db, health
    with db.connect() as c:
        c.execute("INSERT INTO drive_history (key, day, temp, reallocated) VALUES ('Z5ABC167T', %s, 33, 40)", (date.today() - timedelta(days=20),))
        assert health.record(c) == 2
        assert health.record(c) == 2                          # once a day each: updated, not added
        assert c.execute("SELECT count(*) AS n FROM drive_history").fetchone()["n"] == 3
    h = cl.get("/api/drives/Z5ABC167T").json()["history"]
    assert [x["reallocated"] for x in h] == [40, 64] and h[-1]["day"] == date.today().isoformat()
    # a short self-test: the request for the health container
    assert cl.post("/api/drives/Z5ABC167T/test").json() == {"ok": True}
    assert open(os.path.join(st, "health-test")).read() == "/dev/sda sat\n"
    assert cl.get("/api/drives/Z5ABC167T").json()["test_running"] is True
    os.unlink(os.path.join(st, "health-alive"))
    assert cl.post("/api/drives/Z5ABC167T/test").status_code == 409
