import json
from pathlib import Path

import pytest

from amlscreen.audit import AuditLog
from amlscreen.cli import main
from amlscreen.engine import Screener
from amlscreen.models import Subject
from amlscreen.policy import ClientPolicy, PolicyBook
from amlscreen.watchlist import CandidateIndex, load_csv
from amlscreen.workflow import Workflow, WorkflowError

ROOT = Path(__file__).resolve().parent.parent
V1 = ROOT / "data" / "watchlist_v1.csv"
V2 = ROOT / "data" / "watchlist_v2.csv"
POLICY = ROOT / "config" / "clients.json"


@pytest.fixture
def wf(tmp_path):
    entries, version = load_csv(V1)
    return Workflow(Screener(entries, version), PolicyBook.load(POLICY), tmp_path)


SANCTIONED = Subject("CUST-1", "Muhamad Ali Khan", dob="1971-03-14", nationality="PK")
NAMESAKE = Subject("CUST-2", "Mohammed Ali Khan", dob="1994-07-21", nationality="GB")


# ---------- policy ----------
def test_policy_rejects_inverted_thresholds():
    with pytest.raises(ValueError):
        ClientPolicy("bad", review_threshold=90, strong_threshold=80)


def test_policy_version_changes_with_thresholds():
    assert ClientPolicy("a", 80).version() != ClientPolicy("a", 81).version()


def test_unknown_client_is_refused(wf):
    with pytest.raises(KeyError):
        wf.screen(SANCTIONED, "no-such-client")


# ---------- outcomes per client ----------
def test_true_hit_is_strong_match(wf):
    d, case_id = wf.screen(SANCTIONED, "lender-standard")
    assert d.outcome == "STRONG_MATCH" and d.matches[0].entry_id == "S-001" and case_id


def test_namesake_cleared_by_dob_for_lender(wf):
    d, case_id = wf.screen(NAMESAKE, "lender-standard")
    assert d.outcome == "NO_MATCH" and case_id is None


def test_namesake_held_for_review_at_conservative_bank(wf):
    d, case_id = wf.screen(NAMESAKE, "bank-conservative")
    assert d.outcome == "POTENTIAL_MATCH" and "HELD_FOR_REVIEW" in d.matches[0].codes


def test_wallet_does_not_screen_peps(wf):
    d, _ = wf.screen(Subject("C", "Rajesh Kumar Sharma", dob="1962-08-15"), "wallet-lowvalue")
    assert d.outcome == "NO_MATCH"
    d, _ = wf.screen(Subject("C", "Rajesh Kumar Sharma", dob="1962-08-15"), "lender-standard")
    assert d.matches[0].category == "pep"


def test_decision_records_list_and_policy_versions(wf):
    d, _ = wf.screen(SANCTIONED, "lender-standard")
    assert d.list_version == wf.screener.list_version
    assert d.policy_version == wf.policies.get("lender-standard").version()


# ---------- human review ----------
def test_reason_and_reviewer_required(wf):
    _, case_id = wf.screen(NAMESAKE, "bank-conservative")
    with pytest.raises(WorkflowError):
        wf.decide(case_id, "anna", "CLEAR", "ok")
    with pytest.raises(WorkflowError):
        wf.decide(case_id, " ", "CLEAR", "different DOB and nationality on passport")


def test_potential_match_closes_with_one_reviewer(wf):
    _, case_id = wf.screen(NAMESAKE, "bank-conservative")
    case = wf.decide(case_id, "anna", "CLEAR", "different DOB and nationality on passport")
    assert case["status"] == "CLEARED"


def test_strong_match_needs_two_different_reviewers(wf):
    _, case_id = wf.screen(SANCTIONED, "lender-standard")
    assert wf.decide(case_id, "anna", "CONFIRM", "all identifiers match the listing")["status"] == "PENDING_SECOND_REVIEW"
    with pytest.raises(WorkflowError):
        wf.decide(case_id, "anna", "CONFIRM", "approving my own decision again")
    assert wf.decide(case_id, "bilal", "CONFIRM", "agree, passport matches listing")["status"] == "CONFIRMED"


def test_four_eyes_disagreement_escalates(wf):
    _, case_id = wf.screen(SANCTIONED, "lender-standard")
    wf.decide(case_id, "anna", "CLEAR", "thought DOB differed on first look")
    assert wf.decide(case_id, "bilal", "CONFIRM", "DOB actually matches, confirm")["status"] == "ESCALATED"


def test_closed_case_cannot_be_reopened_by_decision(wf):
    _, case_id = wf.screen(NAMESAKE, "bank-conservative")
    wf.decide(case_id, "anna", "CLEAR", "different DOB and nationality on passport")
    with pytest.raises(WorkflowError):
        wf.decide(case_id, "bilal", "CONFIRM", "changing my mind afterwards")


# ---------- suppression of cleared false positives ----------
def test_cleared_false_positive_is_not_raised_again(wf):
    _, case_id = wf.screen(NAMESAKE, "bank-conservative")
    wf.decide(case_id, "anna", "CLEAR", "different DOB and nationality on passport")
    d, again = wf.screen(NAMESAKE, "bank-conservative")
    assert d.outcome == "NO_MATCH" and again is None and d.suppressed == ["S-001"]


def test_suppression_lapses_when_customer_data_changes(wf):
    _, case_id = wf.screen(NAMESAKE, "bank-conservative")
    wf.decide(case_id, "anna", "CLEAR", "different DOB and nationality on passport")
    changed = Subject(NAMESAKE.subject_id, NAMESAKE.name, dob=NAMESAKE.dob, nationality="PK")
    d, again = wf.screen(changed, "bank-conservative")
    assert d.outcome != "NO_MATCH" and again and again != case_id


def test_repeat_screening_does_not_duplicate_open_cases(wf):
    _, first = wf.screen(SANCTIONED, "lender-standard")
    _, second = wf.screen(SANCTIONED, "lender-standard")
    assert first == second and len(wf.cases) == 1


def test_state_persists_across_instances(wf, tmp_path):
    _, case_id = wf.screen(SANCTIONED, "lender-standard")
    entries, version = load_csv(V1)
    wf2 = Workflow(Screener(entries, version), PolicyBook.load(POLICY), tmp_path)
    assert case_id in wf2.cases


# ---------- re-screening ----------
def test_rescreen_uses_only_the_delta(wf):
    new_entries, new_version = load_csv(V2)
    customers = [("lender-standard", Subject("C-6", "Priya Iyer", dob="1986-09-23", nationality="IN")),
                 ("lender-standard", Subject("C-1", "Anna Svensson", dob="1985-04-12", nationality="SE"))]
    summary = wf.rescreen_on_list_update(new_entries, new_version, customers)
    assert (summary["added"], summary["changed"], summary["removed"]) == (2, 1, 1)
    assert len(summary["cases_opened"]) == 1
    assert wf.cases[summary["cases_opened"][0]]["trigger"] == "list_update"
    assert wf.screener.list_version == new_version


def test_rescreen_does_not_re_raise_existing_hit(wf):
    wf.screen(SANCTIONED, "lender-standard")
    new_entries, new_version = load_csv(V2)
    summary = wf.rescreen_on_list_update(new_entries, new_version, [("lender-standard", SANCTIONED)])
    assert summary["cases_opened"] == []   # S-001 unchanged in v2, so not in the delta


# ---------- candidate index ----------
def test_index_returns_same_top_hit_as_exhaustive():
    entries, version = load_csv(V1)
    s = Screener(entries, version)
    pol = ClientPolicy("t", 75)
    for name in ["Muhamad Ali Khan", "Alexandr Volkov", "Hossein Rezai", "Zhang Li Wei"]:
        a = s.screen(Subject("x", name), pol)
        b = s.screen(Subject("x", name), pol, exhaustive=True)
        assert a.matches[0].entry_id == b.matches[0].entry_id


def test_index_filters_by_entity_type():
    entries, _ = load_csv(V1)
    idx = CandidateIndex(entries)
    assert all(e.entity_type == "entity" for e in idx.candidates("Volga Maritime", "entity"))


def test_duplicate_entry_ids_rejected(tmp_path):
    p = tmp_path / "dup.csv"
    p.write_text(V1.read_text(encoding="utf-8") + "S-001,X,sanctions,individual,Dup Name,,,,\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_csv(p)


# ---------- audit ----------
def test_every_step_is_audited_and_chain_verifies(wf):
    _, case_id = wf.screen(SANCTIONED, "lender-standard")
    wf.decide(case_id, "anna", "ESCALATE", "needs MLRO view on the alias")
    events = [r["event"] for r in wf.audit.records()]
    assert events == ["screened", "case_opened", "case_reviewed"]
    assert wf.audit.verify()[0]


def test_tampering_is_detected(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl")
    log.append("screened", "system", {"outcome": "STRONG_MATCH"})
    log.append("case_reviewed", "anna", {"action": "CONFIRM"})
    lines = log.path.read_text().splitlines()
    rec = json.loads(lines[0]); rec["data"]["outcome"] = "NO_MATCH"
    lines[0] = json.dumps(rec, sort_keys=True)
    log.path.write_text("\n".join(lines) + "\n")
    ok, msg = log.verify()
    assert not ok and "line 1" in msg


def test_deleting_a_line_is_detected(tmp_path):
    log = AuditLog(tmp_path / "a.jsonl")
    for i in range(3):
        log.append("screened", "system", {"i": i})
    lines = log.path.read_text().splitlines()
    log.path.write_text("\n".join([lines[0], lines[2]]) + "\n")
    assert not log.verify()[0]


# ---------- CLI smoke ----------
def test_cli_end_to_end(tmp_path, capsys):
    st = str(tmp_path / "st")
    assert main(["--state", st, "screen", "--name", "Mohd Ali Khan", "--dob", "1971-03-14",
                 "--nationality", "PK", "--client", "lender-standard"]) == 0
    assert "STRONG_MATCH" in capsys.readouterr().out
    assert main(["--state", st, "decide", "C-0001", "--action", "clear", "--reviewer", "a", "--reason", "x"]) == 2
    assert main(["--state", st, "audit", "verify"]) == 0
    assert main(["codes"]) == 0
