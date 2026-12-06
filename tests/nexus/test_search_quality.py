"""Search quality gates and search-path security.

The data sets live in tests/data (built by scripts/build_name_cases.py, plus two hand-written hold-out sets).
Fail the build if recall or false positives regress. See docs/SEARCH_AND_EVALUATION.md.
"""
import logging
import random
import string
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import eval_names  # noqa: E402

from amlscreen.matcher import compare_names  # noqa: E402
from amlscreen.normalize import fold  # noqa: E402

# (data set, minimum recall %, maximum false-positive %)
GATES = [(False, 99.0, 2.0), ("holdout", 99.0, 2.0), ("2", 95.0, 2.0)]


@pytest.mark.parametrize("data_set,min_recall,max_fp", GATES, ids=["dev", "holdout1", "holdout2"])
def test_recall_and_false_positive_gates(data_set, min_recall, max_fp):
    stats, fails, _, lat = eval_names.run(data_set)
    pos = [(k, v) for k, v in stats.items() if k not in eval_names.NEG]
    neg = [(k, v) for k, v in stats.items() if k in eval_names.NEG]
    recall = 100 * sum(v[0] for _, v in pos) / sum(v[1] for _, v in pos)
    fp = 100 * sum(v[1] - v[0] for _, v in neg) / sum(v[1] for _, v in neg)
    assert recall >= min_recall, f"recall {recall:.1f}% below {min_recall}%: {[f[0]['query'] for f in fails][:10]}"
    assert fp <= max_fp, f"false positives {fp:.1f}% above {max_fp}%"
    lat.sort()
    assert lat[int(len(lat) * 0.95)] < 150, "p95 candidate+score time over 150 ms on the small test list"


@pytest.mark.parametrize("a,b,min_score", [
    ("Osama bin Laden", "Usama Bin Ladin", 85), ("Bill Thompson", "William Thompson", 85),
    ("Xi Jin Ping", "习近平", 95), ("Владимир Путин", "Vladimir Putin", 95), ("محمد", "Muhammad", 80),
    ("Jinping Xi", "Xi Jinping", 95), ("Hans-Joachim Mueller", "Hans Joachim Müller", 85),
])
def test_known_pairs_score_high(a, b, min_score):
    assert compare_names(a, b).score >= min_score


@pytest.mark.parametrize("a,b,min_score", [("Huawei Technologies Co Ltd", "Huawei Technologies", 95), ("Sberbank", "Sberbank of Russia PJSC", 75)])
def test_known_organisation_pairs(a, b, min_score):
    assert compare_names(a, b, "entity").score >= min_score


@pytest.mark.parametrize("a,b", [
    ("Ali Khan", "Ali Hosseini Khamenei Jr"), ("Hasan Ahmed", "Hussein Ahmed"), ("Lukas Alexander", "Alexander Lukashenko"),
    ("Li Jinping", "Xi Jinping"), ("Wagner Opera Society", "Wagner Group"),
])
def test_known_different_pairs_score_low(a, b):
    assert compare_names(a, b).score < 75


def test_dob_day_month_swap_is_not_a_contradiction():
    from nexus.domain import RefDate
    from nexus.evidence import compare_dob
    agreement, detail, pts = compare_dob("1984-03-08", [RefDate(value="1984-08-03", precision="day")])
    assert agreement.value == "PARTIAL" and "swapped" in detail and pts == 1


# ---------- search-path security ----------

def test_hostile_inputs_never_crash_and_stay_fast():
    rng = random.Random(1)
    nasty = ["\x00", "‮", "​" * 50, "a" * 300, " ".join("a" * 3 for _ in range(150)), "💥" * 40,
             "'; DROP TABLE x;--", "<script>alert(1)</script>", "%s%n%x", "﷽" * 30, "ﷺ" * 10, "\U0001f600".join(["x"] * 40)]
    nasty += ["".join(rng.choice(string.printable + "ёшжاعنم中한") for _ in range(rng.randint(1, 120))) for _ in range(300)]
    t0 = time.perf_counter()
    for s in nasty:
        out = fold(s)
        assert isinstance(out, str)
        compare_names(s, "Vladimir Putin")
    assert time.perf_counter() - t0 < 20


def test_candidate_work_is_bounded():
    from nexus.domain import RefName, SourceRecord
    from nexus.screening import MAX_CANDIDATES, _Index
    recs = [("T", SourceRecord(source_ref=str(i), entity_ref=f"E{i}", programme="X", names=[RefName(full=f"Muhammad Person{i}")]))
            for i in range(MAX_CANDIDATES + 500)]
    ix = _Index.from_records(recs)
    assert len(ix.candidates("Muhammad " * 50, "person")) <= MAX_CANDIDATES


def test_try_it_does_not_log_what_was_searched(tmp_path, monkeypatch, caplog):
    from fastapi.testclient import TestClient
    from nexus.__main__ import main as cli
    from nexus.api import create_app
    monkeypatch.setenv("NEXUS_PUBLIC", "1")
    monkeypatch.setenv("NEXUS_PUBLIC_SOURCES", "SYN-UN,SYN-EU")
    monkeypatch.setenv("NEXUS_DATABASE_URL", f"sqlite:///{tmp_path}/l.db")
    cli(["playground-reset"])
    client = TestClient(create_app(f"sqlite:///{tmp_path}/l.db"))
    secret = "Zebulon Quillfeather"
    with caplog.at_level(logging.DEBUG):
        assert client.post("/v1/sandbox/screenings", json={"name": secret, "dob": "1977-07-07"}).status_code == 200
        client.post("/try", data={"name": secret, "entity_type": "person", "dob": "", "nationality": ""})
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "Quillfeather" not in text and "1977-07-07" not in text
