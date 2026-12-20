from akb import load_progress as lp


def run(events):
    data = {}
    for ts, fields in events:
        data = lp.advance(data, fields, ts)
    return data


def test_stage_times_and_log():
    data = run([(100, {"status": "running", "stage": "backup", "pages": 100}),
                (100.5, {"status": "running", "stage": "backup"}),
                (110, {"status": "running", "stage": "copy"})])
    assert data["started_at"] == 100 and data["pages"] == 100
    assert data["stages"]["backup"] == {"start": 100, "end": 110}
    assert data["stages"]["copy"] == {"start": 110}
    assert [e["stage"] for e in data["log"]] == ["backup", "copy"]


def test_percent_grows_and_eta_shrinks():
    data = run([(0, {"status": "running", "stage": "backup", "pages": 200}),
                (5, {"status": "running", "stage": "copy"}),
                (6, {"status": "running", "stage": "extract"})])
    first = lp.view(data, 10)
    later = lp.view(data, 40)
    assert 0 < first["percent"] < later["percent"] < 100
    assert later["eta"] is not None and 0 < later["eta"] < first["eta"] + 1
    assert [r["state"] for r in later["stages"]][:3] == ["done", "done", "running"]
    assert later["stage_index"] == 3 and later["elapsed"] == 40


def test_done_is_100_and_stops_clock():
    data = run([(0, {"status": "running", "stage": "backup"}),
                (50, {"status": "running", "stage": "index"}),
                (90, {"status": "done", "stage": "done", "book_id": "b"})])
    out = lp.view(data, 5000)
    assert out["percent"] == 100 and out["eta"] is None and out["elapsed"] == 90
    assert all(r["state"] == "done" for r in out["stages"])
    assert out["log"][-1]["event"] == "done"


def test_failure_keeps_stage_and_message_and_retry_restarts():
    data = run([(0, {"status": "running", "stage": "backup"}),
                (10, {"status": "running", "stage": "index"}),
                (20, {"status": "failed", "stage": "index", "message": "Ollama"})])
    out = lp.view(data, 30)
    assert out["eta"] is None and out["elapsed"] == 20 and out["stages"][-1]["state"] == "failed"
    assert out["log"][-1] == {"t": 20, "event": "failed", "stage": "index", "message": "Ollama"}
    again = lp.advance(data, {"status": "running", "stage": "backup"}, 100)
    assert again["started_at"] == 100 and list(again["stages"]) == ["backup"] and len(again["log"]) == 1


def test_prev_is_not_mutated_and_log_is_capped():
    prev = {"status": "running", "stage": "copy", "started_at": 0, "stages": {"copy": {"start": 1}}, "log": []}
    lp.advance(prev, {"status": "running", "stage": "extract"}, 5)
    assert prev["stages"]["copy"] == {"start": 1}
    data = {}
    for i in range(200):
        data = lp.advance(data, {"status": "running", "stage": "backup" if i % 2 else "copy"}, i)
    assert len(data["log"]) <= lp.LOG_LIMIT
