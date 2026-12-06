import pytest

from amlscreen import codes as C
from amlscreen.matcher import compare_names, match_entry
from amlscreen.models import Subject, WatchlistEntry
from amlscreen.normalize import core_tokens, fold, tokens
from amlscreen.phonetic import translit_key
from amlscreen.similarity import jaro_winkler


# ---------- normalisation ----------
def test_fold_strips_accents_case_punctuation():
    assert fold("  José-Luis  O'Neill ") == "jose luis oneill"   # apostrophes join: O'Neill = ONeill, Qa'ida = Qaida
    assert fold("Grzegorz Wiśniewski") == "grzegorz wisniewski"
    assert fold("Straße") == "strasse"


def test_arabic_article_joined_by_hyphen_is_removed():
    assert fold("Al-Rashid") == "rashid"


def test_honorifics_removed_but_never_empties_name():
    assert tokens("Dr. Smt. Anita Deshpande") == ["anita", "deshpande"]
    assert tokens("Sheikh") == ["sheikh"]


def test_legal_forms_removed_for_entities_including_dotted():
    assert tokens("Al Noor General Trading L.L.C.", "entity") == ["al", "noor", "general"]
    assert tokens("Volga Maritime Shipping JSC", "entity") == ["volga", "maritime", "shipping"]


def test_abbreviation_expanded():
    assert tokens("Mohd Ali") == ["muhammad", "ali"]


def test_particles_ignored_for_alignment():
    assert core_tokens("Rashid bin Saeed") == ["rashid", "saeed"]


# ---------- phonetic key ----------
@pytest.mark.parametrize("a,b", [
    ("muhammad", "mohammed"), ("mohamad", "mohamed"), ("aleksandr", "alexander"),
    ("yevgeny", "evgeniy"), ("hossein", "hussain"), ("qasim", "kassim"), ("rashid", "rasheed"),
])
def test_transliteration_variants_collide(a, b):
    assert translit_key(a) == translit_key(b)


@pytest.mark.parametrize("a,b", [
    ("muhammad", "mahmoud"), ("hassan", "hussein"), ("zhang", "chang"),
])
def test_different_names_do_not_collide(a, b):
    assert translit_key(a) != translit_key(b)


def test_jaro_winkler_known_values():
    assert jaro_winkler("martha", "marhta") == pytest.approx(0.961, abs=1e-3)
    assert jaro_winkler("abc", "abc") == 1.0
    assert jaro_winkler("", "abc") == 0.0


# ---------- name comparison ----------
def test_exact():
    r = compare_names("Mohammed Ali Khan", "MOHAMMED ALI KHAN")
    assert r.score == 100 and r.codes == [C.EXACT]


def test_reorder():
    r = compare_names("Khan Mohammed Ali", "Mohammed Ali Khan")
    assert r.score == 97 and C.TOKEN_REORDER in r.codes


def test_spacing_and_particles():
    assert C.SPACING in compare_names("Van Der Berg", "Vanderberg").codes
    r = compare_names("Abdul Rahman Qasim", "Abdulrahman Kassim")
    assert C.SPACING in r.codes and r.score >= 90


def test_transliteration_scores_below_exact():
    r = compare_names("Muhamad Ali Khan", "Mohammed Ali Khan")
    assert C.TRANSLIT_VARIANT in r.codes
    assert 90 <= r.score < 97


def test_initial():
    r = compare_names("J. Smith", "John Smith")
    assert C.INITIAL in r.codes and r.score > 85


def test_missing_middle_name_is_half_penalty():
    r = compare_names("Ivan Sergeyevich", "Ivan Sergeyevich Petrov")      # surname missing: half penalty
    assert r.score == 80 and C.MISSING_TOKEN in r.codes
    r = compare_names("Ivan Petrov", "Ivan Sergeyevich Petrov")           # first + last name only: lighter penalty
    assert r.score == 87 and C.MISSING_TOKEN in r.codes


def test_single_shared_token_is_capped():
    r = compare_names("Imran Khan", "Ahmed Khan")
    assert r.score <= 60


def test_surname_only_query_does_not_reach_review():
    r = compare_names("Khan", "Mohammed Ali Khan")
    assert r.score < 75


def test_explanations_name_the_token_pairs():
    r = compare_names("Evgeny Sokolov", "Yevgeny Sokolov")
    assert any("evgeny" in line and "yevgeny" in line for line in r.explanation)


# ---------- secondary evidence ----------
ENTRY = WatchlistEntry("S-1", "TEST", "individual", "Mohammed Ali Khan",
                       aliases=("Muhammad Ali Khan",), dobs=("1971-03-14",), nationalities=("PK",))


def test_dob_and_nationality_match_raise_score():
    m = match_entry(Subject("x", "Muhamad Ali Khan", dob="1971-03-14", nationality="PK"), ENTRY)
    assert C.DOB_MATCH in m.codes and C.NAT_MATCH in m.codes
    assert m.final_score > m.name_score


def test_dob_mismatch_lowers_score():
    m = match_entry(Subject("x", "Mohammed Ali Khan", dob="1994-07-21", nationality="GB"), ENTRY)
    assert C.DOB_MISMATCH in m.codes and C.NAT_MISMATCH in m.codes
    assert m.final_score == 65


def test_year_only_list_dob():
    e = WatchlistEntry("S-2", "TEST", "individual", "Kim Jong Ryol", dobs=("1969",))
    m = match_entry(Subject("x", "Kim Jong Ryol", dob="1969-02-02"), e)
    assert C.DOB_YEAR_MATCH in m.codes


def test_alias_is_flagged():
    e = WatchlistEntry("S-3", "TEST", "individual", "Carlos Alberto Mendoza Rivas", aliases=("El Ingeniero",))
    m = match_entry(Subject("x", "El Ingeniero"), e)
    assert m.codes[0] == C.ALIAS and m.matched_name == "El Ingeniero"
