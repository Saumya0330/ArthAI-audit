"""M2 T1: pure validator tests (no DB). All PAN/GSTIN values are synthetic."""
from datetime import date

import pytest
from hypothesis import given, settings as h_settings, strategies as st

from app.onboarding import reference_data as ref
from app.onboarding.validators import (
    GSTIN_ALPHABET,
    derive_fy,
    gstin_check_char,
    mask_id,
    validate_gstin,
    validate_llpin,
    validate_pan,
    validate_pan_format,
)


def codes(res):
    return [e.code for e in res.errors]


# ---------------------------------------------------------------------------------- PAN
@pytest.mark.parametrize("pan, holder, constitution", [
    ("ABCPX1234F", "P", "individual"), ("ABCHX1234F", "H", "huf"), ("ABCFX1234F", "F", "partnership_firm"),
    ("ABCFX1234F", "F", "llp"), ("ABCAX1234F", "A", "aop"), ("ABCBX1234F", "B", "boi"),
    ("ABCTX1234F", "T", "trust"), ("ABCJX1234F", "J", "ajp"), ("ABCLX1234F", "L", "local_authority"),
    ("ABCGX1234F", "G", "government"), ("ABCEX1234F", "E", "llp"),
])
def test_valid_pan_per_holder_type(pan, holder, constitution):
    r = validate_pan(pan, constitution)
    assert r.valid and r.derived["holder_type"] == holder and constitution in r.derived["allowed_constitutions"]


def test_pan_normalises_case_and_whitespace():
    r = validate_pan("  abc fx1234 f ")
    assert r.valid and r.normalized == "ABCFX1234F"
    assert r.derived["allowed_constitutions"] == ["partnership_firm", "llp"]


@pytest.mark.parametrize("bad", ["", None, "ABCFX1234", "ABCFX12345F", "ABCF1234FX", "1BCFX1234F", "ABCFXX234F", "ABCFX1234!"])
def test_pan_format_errors(bad):
    assert codes(validate_pan(bad)) == ["PAN_FORMAT"]


def test_company_pan_rejected_with_message():
    r = validate_pan("ABCCX1234F", "individual")
    assert codes(r) == ["PAN_COMPANY_NOT_SUPPORTED"] and "non-corporate" in r.errors[0].message


def test_unknown_fourth_char_rejected():
    assert codes(validate_pan("ABCZX1234F")) == ["PAN_FORMAT"]


def test_constitution_must_match_holder_type():
    assert codes(validate_pan("ABCPX1234F", "partnership_firm")) == ["CONSTITUTION_PAN_MISMATCH"]
    assert codes(validate_pan("ABCEX1234F", "partnership_firm")) == ["CONSTITUTION_PAN_MISMATCH"]


def test_fifth_and_tenth_characters_are_not_checked():
    assert validate_pan("ABCPA1234Z", "individual").valid and validate_pan("ABCPZ1234A", "individual").valid


def test_trust_12ab_warns():
    r = validate_pan("ABCTX1234F", "trust", is_registered_12ab=True)
    assert r.valid and [w.code for w in r.warnings] == ["TRUST_12AB_OUT_OF_SCOPE"]
    assert not validate_pan("ABCTX1234F", "trust", is_registered_12ab=False).warnings


def test_member_pan_format_only_allows_company_holder():
    assert validate_pan_format("abccx1234f").valid
    assert codes(validate_pan_format("nope")) == ["PAN_FORMAT"]


# ---------------------------------------------------------------------------------- GSTIN
# Check characters computed independently; the first is the widely published sample GSTIN.
@pytest.mark.parametrize("first14, check", [
    ("27AAPFU0939F1Z", "V"), ("27AABFX1234Q1Z", "T"), ("29AAAPA1234A1Z", "P"),
    ("07ABCPX1234F1Z", "U"), ("33AAAFT5678K2Z", "S"), ("24AAACX9999B1Z", "X"),
])
def test_checksum_vectors(first14, check):
    assert gstin_check_char(first14) == check
    assert validate_gstin(first14 + check).valid


def test_valid_gstin_derives_state_and_pan_segment():
    r = validate_gstin("27aabfx1234q1zt", pan="AABFX1234Q")
    assert r.valid and r.normalized == "27AABFX1234Q1ZT"
    assert r.derived == {"state_code": "27", "pan_segment": "AABFX1234Q", "state_name": "Maharashtra"}


def test_every_position_mutation_breaks_validation():
    good = "27AABFX1234Q1ZT"
    for i in range(15):
        for ch in "0AZ9":
            if ch == good[i]:
                continue
            mutated = good[:i] + ch + good[i + 1:]
            assert not validate_gstin(mutated).valid, (i, ch)


def test_bad_check_char_only_reports_checksum():
    assert codes(validate_gstin("27AABFX1234Q1ZA")) == ["GSTIN_CHECKSUM"]


def test_bad_state_code_and_checksum_reported_together():
    g = "40AABFX1234Q1Z" + gstin_check_char("40AABFX1234Q1Z")
    assert codes(validate_gstin(g)) == ["GSTIN_STATE_CODE"]  # checksum is right, state is not
    assert codes(validate_gstin("40AABFX1234Q1ZA")) == ["GSTIN_STATE_CODE", "GSTIN_CHECKSUM"]


@pytest.mark.parametrize("state", ["25", "28"])
def test_legacy_state_warns_but_is_valid(state):
    first14 = state + "AABFX1234Q1Z"
    r = validate_gstin(first14 + gstin_check_char(first14))
    assert r.valid and [w.code for w in r.warnings] == ["GSTIN_LEGACY_STATE"]


def test_pan_segment_mismatch():
    assert codes(validate_gstin("27AABFX1234Q1ZT", pan="AABFX9999Q")) == ["GSTIN_PAN_MISMATCH"]


def test_non_standard_vs_format():
    assert codes(validate_gstin("2927ABCDE1234FZ5")) == ["GSTIN_FORMAT"]  # 16 chars
    assert codes(validate_gstin("")) == ["GSTIN_FORMAT"]
    assert codes(validate_gstin("29ABCDE1234F1Z!")) == ["GSTIN_FORMAT"]
    assert codes(validate_gstin("9918ABC12345678")) == ["GSTIN_NON_STANDARD"]  # 15 alnum, UIN-like


def test_entity_number_zero_is_not_standard():
    assert codes(validate_gstin("27AABFX1234Q0ZT")) == ["GSTIN_NON_STANDARD"]


def test_all_state_codes_are_two_digits_and_names_unique():
    assert all(len(c) == 2 and c.isdigit() for c in ref.GST_STATES)
    assert len({n for n, _ in ref.GST_STATES.values()}) == len(ref.GST_STATES)
    assert {c for c, (_n, legacy) in ref.GST_STATES.items() if legacy} == {"25", "28"}


@h_settings(max_examples=300)
@given(
    state=st.sampled_from(sorted(ref.GST_STATES)),
    pan=st.from_regex(r"[A-Z]{5}[0-9]{4}[A-Z]", fullmatch=True),
    entity=st.sampled_from("123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"),
)
def test_property_computed_check_char_always_validates(state, pan, entity):
    first14 = f"{state}{pan}{entity}Z"
    g = first14 + gstin_check_char(first14)
    r = validate_gstin(g, pan=pan)
    assert r.valid and r.derived["pan_segment"] == pan


@h_settings(max_examples=300)
@given(
    pan=st.from_regex(r"[A-Z]{5}[0-9]{4}[A-Z]", fullmatch=True),
    pos=st.integers(0, 13),
    repl=st.sampled_from(GSTIN_ALPHABET),
)
def test_property_single_char_mutation_in_prefix_fails(pan, pos, repl):
    first14 = f"27{pan}1Z"
    g = first14 + gstin_check_char(first14)
    if repl == g[pos]:
        return
    mutated = g[:pos] + repl + g[pos + 1:]
    assert not validate_gstin(mutated).valid


# ---------------------------------------------------------------------------------- LLPIN
def test_llpin():
    assert validate_llpin(" aab-1234 ").valid
    assert codes(validate_llpin("AAB1234")) == ["LLPIN_FORMAT"]
    assert codes(validate_llpin("AB-12345")) == ["LLPIN_FORMAT"]


# ---------------------------------------------------------------------------------- FY / AY
def test_label_to_dates_ay_and_rule_pack():
    r = derive_fy(fy_label="2025-26")
    assert r.valid and (r.fy_start, r.fy_end) == (date(2025, 4, 1), date(2026, 3, 31))
    assert (r.fy_label, r.assessment_year, r.rule_pack) == ("2025-26", "2026-27", "it1961")


def test_century_rollover_label():
    r = derive_fy(fy_label="2099-00")
    assert r.valid and r.assessment_year == "2100-01"


@pytest.mark.parametrize("label", ["2025-27", "2025", "25-26", "2025-2026", "abcd-ef", "2025-25"])
def test_invalid_labels(label):
    assert [e.code for e in derive_fy(fy_label=label).errors] == ["FY_INVALID"]


def test_explicit_dates_derive_label():
    r = derive_fy(fy_start=date(2024, 4, 1), fy_end=date(2025, 3, 31), assessment_year="2025-26")
    assert r.valid and r.fy_label == "2024-25" and r.assessment_year == "2025-26"


def test_fy_end_must_be_31_march():
    r = derive_fy(fy_start=date(2025, 4, 1), fy_end=date(2026, 2, 28))
    assert [e.code for e in r.errors] == ["FY_INVALID"] and r.errors[0].field == "fy_end"


def test_late_start_new_business_is_valid_and_commencement_is_enforced():
    ok = derive_fy(fy_start=date(2025, 7, 15), fy_end=date(2026, 3, 31))
    assert ok.valid and ok.fy_label == "2025-26" and ok.fy_start == date(2025, 7, 15)
    early = derive_fy(fy_start=date(2025, 7, 15), fy_end=date(2026, 3, 31), commencement_date=date(2025, 8, 1))
    assert [e.code for e in early.errors] == ["FY_INVALID"]
    # a standard 1 April start is fine even if the business started later in the year
    assert derive_fy(fy_label="2025-26", commencement_date=date(2025, 8, 1)).valid


def test_fy_start_outside_the_year_invalid():
    assert not derive_fy(fy_start=date(2025, 3, 31), fy_end=date(2026, 3, 31)).valid


def test_ay_mismatch():
    r = derive_fy(fy_label="2025-26", assessment_year="2025-26")
    assert [e.code for e in r.errors] == ["AY_MISMATCH"]
    assert derive_fy(fy_label="2025-26", assessment_year="2026-27").valid


def test_rule_pack_boundary():
    assert derive_fy(fy_start=date(2025, 4, 1), fy_end=date(2026, 3, 31)).rule_pack == "it1961"
    assert derive_fy(fy_label="2026-27").rule_pack == "it2025"
    # the day before / after the boundary, via a late-start year
    assert derive_fy(fy_start=date(2026, 3, 31), fy_end=date(2026, 3, 31)).rule_pack == "it1961"


def test_missing_inputs():
    assert [e.code for e in derive_fy().errors] == ["FY_INVALID"]


# ---------------------------------------------------------------------------------- masking
def test_mask_id():
    assert mask_id("ABCPX1234F") == "ABCPX****F"
    assert mask_id("27AABFX1234Q1ZT") == "27AAB*********T"
    assert mask_id(None) is None and mask_id("AB") == "**"
