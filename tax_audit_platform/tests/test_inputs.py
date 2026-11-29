"""Engagement inputs: definitions, typed values, versioning, file inputs, freezing (M3 §9.6)."""
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.audit import inputs as inputs_mod
from app.models.audit_framework import EngagementInputValue, InputDefinition, RulePack
from app.models.source import SourceFile
from app.models.tenancy import Engagement
from app.services import audit_run_service as svc
from app.services import ingestion_service, input_service, upload_service
from app.services.errors import ConflictError, NotFoundError, ValidationFailedError
from tests import factories as f

pytestmark = pytest.mark.db


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)


async def ready(db, store, **kw):
    return await f.make_audit_ready(db, store, **kw)


async def add_definition(db, **kw):
    pack = (await db.execute(select(RulePack).where(RulePack.pack_id == "it1961"))).scalar_one()
    d = InputDefinition(rule_pack_id=pack.id, **kw)
    db.add(d)
    await db.commit()
    return d


class FakeUpload:
    def __init__(self, name: str, data: bytes):
        self.filename, self.size, self._data = name, len(data), data

    async def read(self, n: int = -1) -> bytes:
        data, self._data = self._data, b""
        return data


async def put(db, eng, key, value=None, **kw):
    return await input_service.put_input(db, eng.firm_id, eng.id, key, value=value, **kw)


async def test_shipped_definitions_for_a_partnership(db_session, file_store):
    eng = await ready(db_session, file_store)
    defs = await input_service.list_definitions(db_session, eng.firm_id, eng.id)
    assert [d.key for d in defs] == sorted(["engagement.team", "materiality.basis_note", "materiality.overall", "materiality.performance",
                                            "inventory.closing_stock_value", "inventory.valuation_basis", "m4.ageing_buckets", "m4.arithmetic_tolerance", "m4.opening_tolerance", "prior_year.audited", "prior_year.ledger_links", "prior_year.source", "prior_year.tb_file",
                                            "m6.additional_holidays", "m6.backdate_days", "m6.capital_keywords", "m6.duplicate_window_days", "m6.generic_narrations", "m6.include_govt_payments", "m6.large_txn_threshold", "m6.personal_keywords", "m6.round_amount_min", "m6.round_amount_multiple", "m6.split_window_days", "m6.weekly_offs",
                                            "fs.business_type", "fs.current_tax", "fs.entity_level", "fs.notes_text", "fs.profit_appropriation_mode", "fs.rounding", "fs.signatories", "m7.authorised_journal_users", "m7.benford_min_population", "m7.books_close_date", "m7.cluster_min_lines", "m7.high_value_threshold", "m7.period_end_days", "m7.rare_user_max_share_pct", "m7.reversal_window_days", "m7.score_threshold", "m7.seldom_used_max_entries", "c18.blocks", "c20b.deposits", "c21c.partners", "c22.vendors", "c25.items", "c26.sums", "tds.preceding_year_turnover", "tds.return_due_date", "tds.statements", "tds.subsequent_payments", "tds.tan", "tds.transporter_declarations", "m9.amount_tolerance", "m9.clause44_exempt_ledgers", "m9.company_gstin", "m9.date_window_days", "m9.gstr3b_manual", "m9.include_2b_periods_after_fy"])
    assert {d.key: d.type for d in defs}["engagement.team"] == "table"


async def test_constitution_filter(db_session, file_store):
    eng = await ready(db_session, file_store)
    await add_definition(db_session, key="trust.only", label="Trust only", type="text", applies_to_constitutions=["trust"])
    await add_definition(db_session, key="firm.only", label="Firm only", type="text", applies_to_constitutions=["partnership_firm", "llp"])
    keys = {d.key for d in await input_service.list_definitions(db_session, eng.firm_id, eng.id)}
    assert "firm.only" in keys and "trust.only" not in keys
    with pytest.raises(NotFoundError):
        await put(db_session, eng, "trust.only", "x")


async def test_versioning_current_flag_and_history(db_session, file_store):
    eng = await ready(db_session, file_store)
    v1 = await put(db_session, eng, "materiality.overall", "50000.00", note="first")
    v2 = await put(db_session, eng, "materiality.overall", "75000.50", note="revised", actor_id=None)
    assert (v1.version, v2.version, v2.value, v2.is_current) == (1, 2, "75000.50", True)
    hist = await input_service.history(db_session, eng.firm_id, eng.id, "materiality.overall")
    assert [(h.version, h.value, h.is_current) for h in hist] == [(2, "75000.50", True), (1, "50000.00", False)]
    current = await inputs_mod.current_values(db_session, eng.id)
    assert current["materiality.overall"].value == "75000.50"
    listing = await input_service.list_inputs(db_session, eng.firm_id, eng.id)
    item = next(i for i in listing["items"] if i["key"] == "materiality.overall")
    assert (item["source"], item["value"], item["version"], item["note"]) == ("entered", "75000.50", 2, "revised")
    assert next(i for i in listing["items"] if i["key"] == "materiality.performance")["source"] == "missing"


async def test_type_validation(db_session, file_store):
    eng = await ready(db_session, file_store)
    for key, bad in (
        ("materiality.overall", 5.5),  # float
        ("materiality.overall", "abc"),
        ("materiality.overall", None),
        ("materiality.basis_note", 12),
        ("engagement.team", [{"user_id": "u", "role": "boss"}]),  # not an allowed role
        ("engagement.team", [{"user_id": "u"}]),  # missing column
        ("engagement.team", "nope"),
    ):
        with pytest.raises(ValidationFailedError) as exc:
            await put(db_session, eng, key, bad)
        assert exc.value.errors[0]["code"] == "FIELD_INVALID" and exc.value.errors[0]["field"] == "value", (key, bad)
    team = await put(db_session, eng, "engagement.team", [{"user_id": "u1", "role": "preparer"}, {"user_id": "u2", "role": "partner"}])
    assert team.value["rows"] == [{"user_id": "u1", "role": "preparer"}, {"user_id": "u2", "role": "partner"}]
    assert (await put(db_session, eng, "materiality.basis_note", "5% of PBT")).value == "5% of PBT"
    with pytest.raises(NotFoundError):
        await put(db_session, eng, "no.such.input", "x")
    with pytest.raises(NotFoundError):
        await input_service.history(db_session, eng.firm_id, eng.id, "no.such.input")


async def test_cross_firm_and_locked_engagement(db_session, file_store):
    eng = await ready(db_session, file_store)
    other = await f.make_firm(db_session, "Other CA")
    await db_session.commit()
    with pytest.raises(NotFoundError):
        await input_service.put_input(db_session, other.id, eng.id, "materiality.overall", value="1.00")
    with pytest.raises(NotFoundError):
        await input_service.list_inputs(db_session, other.id, eng.id)
    (await db_session.get(Engagement, eng.id)).status = "signed_off"
    await db_session.commit()
    with pytest.raises(ConflictError, match="signed_off"):
        await put(db_session, eng, "materiality.overall", "1.00")
    assert (await input_service.list_inputs(db_session, eng.firm_id, eng.id))["items"]  # reads still fine


async def test_file_input_flow_and_input_documents_are_not_tally_exports(db_session, file_store):
    eng = await ready(db_session, file_store)
    await add_definition(db_session, key="books.stock_statement", label="Stock statement", type="file",
                         required_for_stages=["t.stage"])
    listing = await input_service.list_inputs(db_session, eng.firm_id, eng.id)
    assert listing["missing_required"] == {"t.stage": ["books.stock_statement"], "m8.statements": ["fs.entity_level"], "m9.gst": ["m9.company_gstin"]}

    with pytest.raises(ValidationFailedError) as exc:
        await put(db_session, eng, "books.stock_statement", "text is not a file")
    assert exc.value.errors[0]["field"] == "file_id"

    sf = await upload_service.receive_upload(db_session, file_store, eng.firm_id, eng.id,
                                             FakeUpload("stock.pdf", b"%PDF fake"), kind="input_document")
    assert sf.kind == "input_document"
    row = await put(db_session, eng, "books.stock_statement", file_id=sf.id)
    assert row.file_id == sf.id and row.value is None

    # a Tally export cannot be used as an input document, nor the other way round
    tally = (await db_session.execute(select(SourceFile).where(SourceFile.kind == "tally_export"))).scalars().first()
    with pytest.raises(ValidationFailedError):
        await put(db_session, eng, "books.stock_statement", file_id=tally.id)
    with pytest.raises(ValidationFailedError):
        await put(db_session, eng, "materiality.overall", "1.00", file_id=sf.id)
    with pytest.raises(ConflictError, match="input document"):
        await ingestion_service.start_ingestion(db_session, eng.firm_id, sf.id)
    page = await ingestion_service.list_uploads(db_session, eng.firm_id, eng.id, 50, 0)
    assert sf.id not in {u.file_id for u in page.items} and page.total == 1  # only the Tally export

    listing = await input_service.list_inputs(db_session, eng.firm_id, eng.id)
    assert listing["missing_required"] == {"m8.statements": ["fs.entity_level"], "m9.gst": ["m9.company_gstin"]}
    assert next(i for i in listing["items"] if i["key"] == "books.stock_statement")["file_id"] == sf.id


async def test_defaults_derived_defaults_and_freezing(db_session, file_store, queued):
    eng = await ready(db_session, file_store)
    await add_definition(db_session, key="t.with_default", label="d", type="money", default="123.00")
    await add_definition(db_session, key="t.derived", label="x", type="text", default="$derived")
    await add_definition(db_session, key="t.underived", label="y", type="text", default="$derived")

    saved = inputs_mod.clear_extensions_for_tests()
    try:
        @inputs_mod.register_input_default("t.derived")
        async def derive(db, engagement):
            return "from-prior-year"

        @inputs_mod.register_input_default("t.underived")
        async def nothing(db, engagement):
            return None

        await put(db_session, eng, "materiality.overall", "50000.00")
        run = await svc.start_run(db_session, eng.firm_id, eng.id, svc.StartRequest(stages=["framework.selftest"]))
    finally:
        inputs_mod.restore_extensions(saved)

    vals = run.inputs_frozen["values"]
    assert vals["materiality.overall"] == {"type": "money", "value": "50000.00", "file_id": None, "source": "entered"}
    assert vals["t.with_default"]["source"] == "default" and vals["t.with_default"]["value"] == "123.00"
    assert vals["t.derived"] == {"type": "text", "value": "from-prior-year", "file_id": None, "source": "derived"}
    assert "t.underived" not in vals and "materiality.performance" not in vals
    assert run.inputs_digest == inputs_mod.inputs_digest(run.inputs_frozen)
    # later edits do not change the frozen run
    await put(db_session, eng, "materiality.overall", "99999.00")
    await db_session.refresh(run)
    assert run.inputs_frozen["values"]["materiality.overall"]["value"] == "50000.00"
    assert Decimal(run.inputs_frozen["values"]["materiality.overall"]["value"]) == Decimal("50000")


async def test_digest_changes_only_when_inputs_change(db_session, file_store):
    eng = await ready(db_session, file_store)
    pack = (await db_session.execute(select(RulePack).where(RulePack.pack_id == "it1961"))).scalar_one()
    a = await inputs_mod.freeze_inputs(db_session, eng, [pack.id])
    b = await inputs_mod.freeze_inputs(db_session, eng, [pack.id])
    assert inputs_mod.inputs_digest(a) == inputs_mod.inputs_digest(b)
    await put(db_session, eng, "materiality.basis_note", "x")
    c = await inputs_mod.freeze_inputs(db_session, eng, [pack.id])
    assert inputs_mod.inputs_digest(c) != inputs_mod.inputs_digest(a)
    assert len((await db_session.execute(select(EngagementInputValue))).scalars().all()) == 1
