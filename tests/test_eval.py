"""Guards the headline numbers in the README so they cannot silently drift."""

from eval.run_eval import run


def _row(rows, name):
    return next(r for r in rows if r["name"] == name)


def test_engine_beats_whole_name_fuzzy_on_false_alerts_without_losing_recall():
    rows, meta = run()
    fuzzy = _row(rows, "whole-name fuzzy baseline (JW>=0.85)")
    lender = _row(rows, "engine: lender-standard")
    assert meta["positives"] == 52 and meta["negatives"] == 38
    assert lender["recall"] >= fuzzy["recall"]
    assert lender["fa"] < fuzzy["fa"]


def test_exact_baseline_misses_most_variants():
    rows, _ = run()
    assert _row(rows, "exact-name baseline")["recall"] < 0.5


def test_candidate_index_loses_nothing_on_this_set():
    indexed, _ = run(exhaustive=False)
    full, _ = run(exhaustive=True)
    for a, b in zip(indexed, full):
        assert (a["tp"], a["fa"]) == (b["tp"], b["fa"])
