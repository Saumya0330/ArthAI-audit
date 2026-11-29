"""M2 DQ017: Tally company PAN/GSTIN vs client profile (needs PostgreSQL)."""
from pathlib import Path

import pytest

from tests import factories as f

GOLDEN = Path(__file__).parent / "golden_files"
PAN, GSTIN = f.COMPANY_IDENTITY_PAN, f.COMPANY_IDENTITY_GSTIN


def test_golden_gstin_checksum_is_valid():
    from app.onboarding.validators import validate_gstin

    assert validate_gstin(GSTIN, pan=PAN).valid


async def run(db, store, *, client_pan, gstin_registered, content=None, legacy=False):
    from app.models.tenancy import Client

    client = await f.make_onboarded_client(db, pan=client_pan, gstin=gstin_registered)
    if legacy:
        c = await db.get(Client, client.id)
        c.onboarding_status = "legacy"
        await db.commit()
    eng = await f.make_engagement(db, client=client)
    job = await f.ingest(db, store, eng, content or (GOLDEN / "company_identity.xml").read_bytes())
    return job, [i for i in await f.issues_of(db, job.id) if i.code == "DQ017"]


@pytest.mark.db
async def test_matching_identity_no_issue(db_session, file_store):
    job, issues = await run(db_session, file_store, client_pan=PAN, gstin_registered=GSTIN)
    assert issues == [] and job.gate_result == "pass"


@pytest.mark.db
async def test_pan_mismatch_is_masked_warning(db_session, file_store):
    job, issues = await run(db_session, file_store, client_pan="ZZZFX9999Z", gstin_registered=GSTIN)
    pan_issues = [i for i in issues if i.context["field"] == "INCOMETAXNUMBER"]
    assert len(pan_issues) == 1 and pan_issues[0].severity == "warning"
    assert pan_issues[0].context == {"field": "INCOMETAXNUMBER", "tally": "ABCFX****F", "client": "ZZZFX****Z"}
    assert PAN not in pan_issues[0].message and PAN not in str(pan_issues[0].context)
    assert job.gate_result == "pass_with_warnings"


@pytest.mark.db
async def test_gstin_not_registered_for_client(db_session, file_store):
    job, issues = await run(db_session, file_store, client_pan=PAN, gstin_registered=None)
    assert [i.context["field"] for i in issues] == ["GSTREGISTRATIONNUMBER"]
    assert GSTIN not in str(issues[0].context) and issues[0].context["tally"] == "27ABC*********D"


@pytest.mark.db
async def test_other_registered_gstin_does_not_match(db_session, file_store):
    other = f.synthetic_gstin(PAN, "29")
    _job, issues = await run(db_session, file_store, client_pan=PAN, gstin_registered=other)
    assert len(issues) == 1


@pytest.mark.db
async def test_legacy_client_no_issue(db_session, file_store):
    _job, issues = await run(db_session, file_store, client_pan="ZZZFX9999Z", gstin_registered=None, legacy=True)
    assert issues == []


@pytest.mark.db
async def test_company_without_identity_fields_no_issue(db_session, file_store):
    """M1 golden files carry no PAN/GSTIN on COMPANY, so their expected issue lists are unchanged."""
    job, issues = await run(
        db_session, file_store, client_pan="ZZZFX9999Z", gstin_registered=None,
        content=(GOLDEN / "minimal_valid.xml").read_bytes(),
    )
    assert issues == [] and job.gate_result == "pass"


def test_gstin_list_variants_are_read_defensively():
    from app.quality.checks import _company_gstins

    assert _company_gstins({"GSTREGISTRATIONNUMBER": [" 27abcfx1234f1zd ", "", None]}) == ["27ABCFX1234F1ZD"]
    assert _company_gstins({"GSTREGISTRATIONS.LIST": {"GSTREGISTRATIONNUMBER": GSTIN}}) == [GSTIN]
    assert _company_gstins({"GSTREGISTRATIONNUMBER": {"unexpected": "shape"}}) == []
    assert _company_gstins({}) == []
