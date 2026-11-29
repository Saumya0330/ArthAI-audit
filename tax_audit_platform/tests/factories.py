"""Test-data factories.

Two kinds:
  1. DB entity factories (firm / client / engagement / source file / job).
  2. A *logical* Tally dataset builder that renders the same books to XML **and** JSON, so the
     two adapters can be checked against each other and the golden files can be regenerated.
"""
from __future__ import annotations

import hashlib
import io
import itertools
import json
import uuid
from copy import deepcopy
from datetime import date
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.adapters.base import PARSER_VERSION
from app.models.onboarding import ClientGstRegistration, EngagementMember
from app.models.source import IngestionJob, SourceFile
from app.models.tenancy import AppUser, Client, Engagement, Firm
from app.storage.base import FileStore

FY_START = date(2024, 4, 1)
FY_END = date(2025, 3, 31)


# =============================================================================================
# DB entity factories
# =============================================================================================
async def make_firm(db: AsyncSession, name: str = "Test Firm") -> Firm:
    firm = Firm(name=name)
    db.add(firm)
    await db.flush()
    return firm


async def make_user(db: AsyncSession, firm: Firm, email: str = "auditor@example.com") -> AppUser:
    user = AppUser(firm_id=firm.id, email=email)
    db.add(user)
    await db.flush()
    return user


async def make_client(
    db: AsyncSession, firm: Firm, name: str = "Test Client Pvt Ltd", pan: str = "ABCDE1234F"
) -> Client:
    """M1-era factory: deliberately NOT validated (legacy-style row). Defaults must not change."""
    client = Client(firm_id=firm.id, name=name, pan=pan, constitution="company")
    db.add(client)
    await db.flush()
    return client


DEFAULT_FIRM_NAME = "Test Firm"
_pan_counter = itertools.count(1)


def unique_pan() -> str:
    """Synthetic, format-valid PAN (4th char 'F' = firm) unique within a test process."""
    n = next(_pan_counter)
    return f"AAAF{chr(65 + n % 26)}{n % 10000:04d}Z"


async def default_firm(db: AsyncSession) -> Firm:
    """The firm the API test client acts as (M2 T12: M1 routes are firm-scoped)."""
    firm = (await db.execute(select(Firm).where(Firm.name == DEFAULT_FIRM_NAME))).scalars().first()
    if firm is None:
        firm = await make_firm(db, DEFAULT_FIRM_NAME)
        await db.commit()
    return firm


async def make_engagement(
    db: AsyncSession, firm: Firm | None = None, client: Client | None = None,
    fy_start: date = FY_START, fy_end: date = FY_END,
) -> Engagement:
    firm = firm or await default_firm(db)
    client = client or await make_client(db, firm, pan=unique_pan())
    eng = Engagement(
        firm_id=firm.id, client_id=client.id, fy_start=fy_start, fy_end=fy_end,
        assessment_year="2025-26",
    )
    db.add(eng)
    await db.commit()
    return eng


async def make_onboarded_client(
    db: AsyncSession, firm: Firm | None = None, *, name: str = "X Traders", pan: str | None = None,
    constitution: str = "partnership_firm", gstin: str | None = None,
) -> Client:
    """M2 factory: a validated, non-corporate client (default: partnership firm, synthetic PAN)."""
    firm = firm or await default_firm(db)
    pan = pan or unique_pan()
    client = Client(
        firm_id=firm.id, name=name, pan=pan, pan_holder_type=pan[3], constitution=constitution,
        state_code="27", gst_registration_status="registered" if gstin else "unknown",
        onboarding_status="complete",
    )
    db.add(client)
    await db.flush()
    if gstin:
        db.add(ClientGstRegistration(
            firm_id=firm.id, client_id=client.id, gstin=gstin, state_code=gstin[:2], is_primary=True,
        ))
    await db.commit()
    return client


def synthetic_gstin(pan: str, state: str = "27", entity: str = "1") -> str:
    """Format- and checksum-valid GSTIN for a PAN (synthetic: no real registration)."""
    from app.onboarding.validators import gstin_check_char

    first14 = f"{state}{pan}{entity}Z"
    return first14 + gstin_check_char(first14)


async def make_member(
    db: AsyncSession, engagement: Engagement, *, name: str = "Partner A", role: str = "partner",
    share: str | None = "50", pan: str | None = None,
) -> EngagementMember:
    from decimal import Decimal

    m = EngagementMember(
        firm_id=engagement.firm_id, engagement_id=engagement.id, name=name, role=role, pan=pan,
        profit_share_pct=Decimal(share) if share is not None else None,
    )
    db.add(m)
    await db.commit()
    return m


async def make_source_file_and_job(
    db: AsyncSession, store: FileStore, engagement: Engagement, content: bytes,
    filename: str = "export.xml",
) -> tuple[SourceFile, IngestionJob]:
    sha = hashlib.sha256(content).hexdigest()
    uri = store.store(sha, io.BytesIO(content))
    sf = SourceFile(
        firm_id=engagement.firm_id, engagement_id=engagement.id, filename=filename,
        sha256=sha, size_bytes=len(content), storage_uri=uri,
    )
    db.add(sf)
    await db.flush()
    job = IngestionJob(source_file_id=sf.id, adapter_profile="pending", parser_version=PARSER_VERSION)
    db.add(job)
    await db.commit()
    return sf, job


async def make_job(db: AsyncSession, source_file: SourceFile) -> IngestionJob:
    job = IngestionJob(source_file_id=source_file.id, adapter_profile="pending", parser_version=PARSER_VERSION)
    db.add(job)
    await db.commit()
    return job


async def ingest(
    db: AsyncSession, store: FileStore, engagement: Engagement, content: bytes,
    filename: str = "export.xml",
) -> IngestionJob:
    """Create file + job rows and run the full pipeline in-process (what the worker does)."""
    from app.ingestion.pipeline import run_ingestion_pipeline

    _sf, job = await make_source_file_and_job(db, store, engagement, content, filename)
    await run_ingestion_pipeline(job.id, db, store)
    await db.refresh(job)
    return job


async def make_audit_ready(
    db: AsyncSession, store: FileStore, *, content: bytes | None = None, fy_label: str = "2025-26",
    activate: bool = True, load_rules_first: bool = True, members: bool = True, profile: bool = True,
    ack_warnings: bool = False,
) -> Engagement:
    """An engagement that passes the M3 run gate: rules loaded, valid partnership client with two
    partners, saved profile, ingested books and an ACTIVE snapshot (FY 2025-26 by default)."""
    from app.config import settings
    from app.audit.packs import load_rules
    from app.schemas.onboarding import ProfileBody
    from app.services import engagement_service, onboarding_service, snapshot_service

    if load_rules_first:
        await load_rules(db, settings.rules_path, enable_selftest=True)
    firm = await default_firm(db)
    client = await make_onboarded_client(db, firm)
    eng = await engagement_service.create_for_client(db, firm.id, client, fy_label=fy_label)
    if members:
        await make_member(db, eng, name="Partner A", share="60")
        await make_member(db, eng, name="Partner B", share="40")
    if profile:
        await onboarding_service.put_profile(
            db, firm.id, eng.id, ProfileBody(activity_type="business", audited_under_other_law="no"))
    if content is not None or activate:
        content = content or render_xml(minimal_valid_fy2025())
        job = await ingest(db, store, eng, content)
        if ack_warnings:  # the run gate needs every ingestion warning dispositioned
            from app.models.staging import IngestionIssue

            for issue in (await db.execute(select(IngestionIssue).where(
                    IngestionIssue.job_id == job.id, IngestionIssue.severity == "warning"))).scalars():
                issue.disposition = "acknowledged"
            await db.commit()
        if activate:
            snap = await snapshot_of(db, job.id)
            await snapshot_service.activate_snapshot(db, firm.id, snap.id)
    return eng


async def issues_of(db: AsyncSession, job_id: uuid.UUID) -> list:
    from sqlalchemy import select

    from app.models.staging import IngestionIssue

    return list((await db.execute(select(IngestionIssue).where(IngestionIssue.job_id == job_id))).scalars())


async def issue_codes(db: AsyncSession, job_id: uuid.UUID) -> dict[str, str]:
    """{code: severity} — handy for assertions (a code never mixes severities in our fixtures)."""
    return {i.code: i.severity for i in await issues_of(db, job_id)}


async def snapshot_of(db: AsyncSession, job_id: uuid.UUID):
    from sqlalchemy import select

    from app.models.source import DataSnapshot

    return (await db.execute(select(DataSnapshot).where(DataSnapshot.job_id == job_id))).scalar_one_or_none()


# =============================================================================================
# Logical Tally dataset
# =============================================================================================
Payload = dict[str, Any]


def entry(ledger: str, amount: str, deemed: str, **extra: Any) -> Payload:
    """One ``ALLLEDGERENTRIES.LIST`` item. Debit = negative amount + deemed Yes (Tally rule)."""
    return {"LEDGERNAME": ledger, "ISDEEMEDPOSITIVE": deemed, "AMOUNT": amount, **extra}


def debit(ledger: str, amount: str, **extra: Any) -> Payload:
    return entry(ledger, f"-{amount}", "Yes", **extra)


def credit(ledger: str, amount: str, **extra: Any) -> Payload:
    return entry(ledger, amount, "No", **extra)


def voucher(
    guid: str, vtype: str, number: str, day: str, entries: list[Payload], *,
    party: str | None = None, alter_id: int = 1, narration: str = "", **flags: str,
) -> Payload:
    p: Payload = {
        "GUID": guid, "MASTERID": guid.split("-")[-1], "ALTERID": str(alter_id),
        "VOUCHERTYPENAME": vtype, "VOUCHERNUMBER": number, "DATE": day,
        "NARRATION": narration, "ISCANCELLED": "No", "ISOPTIONAL": "No", "ISPOSTDATED": "No",
        "ALLLEDGERENTRIES.LIST": entries[0] if len(entries) == 1 else entries,
    }
    if party:
        p["PARTYLEDGERNAME"] = party
    p.update(flags)
    return p


def minimal_valid() -> dict[str, Any]:
    """3 groups, 5 ledgers, 8 vouchers — balanced, in period, no DQ issues.

    Hand-verified expectations live in ``golden_files/expected/``.
    """
    return {
        "company": {
            "NAME": "Test Co", "GUID": "co-1", "STARTINGFROM": "20240401", "ENDINGAT": "20250331",
        },
        "groups": [
            {"NAME": "Sundry Debtors", "PARENT": "Current Assets", "GUID": "grp-1"},
            {"NAME": "Bank Accounts", "PARENT": "Current Assets", "GUID": "grp-2"},
            {"NAME": "Sales Accounts", "PARENT": "", "GUID": "grp-3"},
        ],
        "ledgers": [
            {"NAME": "ABC Traders", "PARENT": "Sundry Debtors", "GUID": "led-1",
             "OPENINGBALANCE": "-10000.00", "ISDEEMEDPOSITIVE": "Yes",
             "INCOMETAXNUMBER": "AAAPA1234A", "PARTYGSTIN": "27AAAPA1234A1Z5"},
            {"NAME": "HDFC Bank", "PARENT": "Bank Accounts", "GUID": "led-2",
             "OPENINGBALANCE": "-50000.00", "ISDEEMEDPOSITIVE": "Yes"},
            {"NAME": "Sales", "PARENT": "Sales Accounts", "GUID": "led-3",
             "OPENINGBALANCE": "0", "ISDEEMEDPOSITIVE": "No"},
            {"NAME": "Owner Capital", "PARENT": "Capital Account", "GUID": "led-4",
             "OPENINGBALANCE": "60000.00", "ISDEEMEDPOSITIVE": "No"},
            {"NAME": "Office Rent", "PARENT": "Indirect Expenses", "GUID": "led-5",
             "OPENINGBALANCE": "0", "ISDEEMEDPOSITIVE": "Yes"},
        ],
        "vouchers": [
            voucher("v-1", "Sales", "1", "20240410", party="ABC Traders", alter_id=11, entries=[
                debit("ABC Traders", "1180.00", ISPARTYLEDGER="Yes", **{"BILLALLOCATIONS.LIST": {
                    "NAME": "INV-1", "BILLTYPE": "New Ref", "AMOUNT": "-1180.00",
                    "BILLCREDITPERIOD": "30 Days"}}),
                credit("Sales", "1180.00")]),
            voucher("v-2", "Sales", "2", "20240615", party="ABC Traders", alter_id=12, entries=[
                debit("ABC Traders", "2360.00", ISPARTYLEDGER="Yes"), credit("Sales", "2360.00")]),
            voucher("v-3", "Receipt", "1", "20240701", party="ABC Traders", alter_id=13, entries=[
                debit("HDFC Bank", "1180.00"), credit("ABC Traders", "1180.00", ISPARTYLEDGER="Yes")]),
            voucher("v-4", "Payment", "1", "20240801", alter_id=14, entries=[
                debit("Office Rent", "500.00"), credit("HDFC Bank", "500.00")]),
            voucher("v-5", "Sales", "3", "20241005", party="ABC Traders", alter_id=15, entries=[
                debit("ABC Traders", "5900.00", ISPARTYLEDGER="Yes"), credit("Sales", "5900.00")]),
            voucher("v-6", "Journal", "1", "20241101", alter_id=16, entries=[
                debit("Office Rent", "200.00"), credit("Owner Capital", "200.00")]),
            voucher("v-7", "Receipt", "2", "20250115", party="ABC Traders", alter_id=17, entries=[
                debit("HDFC Bank", "2000.00"), credit("ABC Traders", "2000.00", ISPARTYLEDGER="Yes")]),
            voucher("v-8", "Payment", "2", "20250310", alter_id=18, entries=[
                debit("Office Rent", "300.00"), credit("HDFC Bank", "300.00")]),
        ],
    }


def _variant(mutator) -> dict[str, Any]:
    ds = deepcopy(minimal_valid())
    mutator(ds)
    return ds


def unbalanced_voucher() -> dict[str, Any]:  # DQ003 (+ DQ011 as the books no longer balance)
    def m(ds):
        ds["vouchers"][1]["ALLLEDGERENTRIES.LIST"][1]["AMOUNT"] = "2300.00"
    return _variant(m)


def missing_ledger_ref() -> dict[str, Any]:  # DQ004
    def m(ds):
        ds["vouchers"][3]["ALLLEDGERENTRIES.LIST"][0]["LEDGERNAME"] = "No Such Ledger"
    return _variant(m)


def duplicate_guid() -> dict[str, Any]:  # DQ006
    def m(ds):
        ds["vouchers"][7]["GUID"] = ds["vouchers"][6]["GUID"]
    return _variant(m)


def out_of_period() -> dict[str, Any]:  # DQ007 (warning)
    def m(ds):
        ds["vouchers"][6]["DATE"] = "20250415"
    return _variant(m)


def single_element_lists() -> dict[str, Any]:
    """Every ``.LIST`` holds exactly one element, incl. ledger postings inside an inventory
    entry's ACCOUNTINGALLOCATIONS.LIST (how Tally books sales against a stock item)."""
    def m(ds):
        ds["stock_items"] = [{"NAME": "Widget", "BASEUNITS": "Nos", "OPENINGBALANCE": "10 Nos",
                              "OPENINGVALUE": "-1000.00", "HSNCODE": "8471", "GUID": "stk-1"}]
        ds["vouchers"] = [
            voucher("v-1", "Sales", "1", "20240410", party="ABC Traders", alter_id=11, entries=[
                debit("ABC Traders", "1180.00", ISPARTYLEDGER="Yes", **{"BILLALLOCATIONS.LIST": {
                    "NAME": "INV-1", "BILLTYPE": "New Ref", "AMOUNT": "-1180.00"}})])
            | {"ALLINVENTORYENTRIES.LIST": {
                "STOCKITEMNAME": "Widget", "ACTUALQTY": " 5 Nos", "RATE": "236.00/Nos",
                "AMOUNT": "1180.00", "ISDEEMEDPOSITIVE": "No",
                "BATCHALLOCATIONS.LIST": {"GODOWNNAME": "Main Location", "BATCHNAME": "Primary Batch"},
                "ACCOUNTINGALLOCATIONS.LIST": credit("Sales", "1180.00")}},
        ]
    return _variant(m)


def edge_cases() -> dict[str, Any]:
    """Cancelled / optional / post-dated vouchers, name-case & Unicode handling, near-duplicate
    ledger names, and a party ledger without PAN/GSTIN."""
    def m(ds):
        decomposed = "Café Supplies"  # 'e' + combining acute
        ds["ledgers"] += [
            {"NAME": "Café Supplies", "PARENT": "Sundry Creditors", "GUID": "led-6",
             "OPENINGBALANCE": "0", "ISDEEMEDPOSITIVE": "No"},
            {"NAME": "  Petty Cash  ", "PARENT": "Cash-in-Hand", "GUID": "led-7",
             "OPENINGBALANCE": "0", "ISDEEMEDPOSITIVE": "Yes"},
            {"NAME": "PETTY CASH", "PARENT": "Cash-in-Hand", "GUID": "led-8",
             "OPENINGBALANCE": "0", "ISDEEMEDPOSITIVE": "Yes"},
        ]
        ds["vouchers"] += [
            voucher("v-9", "Sales", "4", "20250201", party="abc traders", alter_id=19,
                    ISCANCELLED="Yes", entries=[debit("ABC Traders", "100.00"), credit("Sales", "100.00")]),
            voucher("v-10", "Journal", "2", "20250202", alter_id=20, ISOPTIONAL="Yes", entries=[
                debit("Office Rent", "50.00"), credit(decomposed, "50.00")]),
            voucher("v-11", "Journal", "3", "20250203", alter_id=21, ISPOSTDATED="Yes", entries=[
                debit("  petty cash", "10.00"), credit("Owner Capital", "10.00")]),
        ]
    return _variant(m)


def minimal_valid_fy2025() -> dict[str, Any]:
    """The same books dated FY 2025-26 (so rule pack it1961 v1 supports it, M3 §13).

    Two vouchers are resized so the selftest rule's transaction-date threshold matters
    (5000.00 until 2025-09-30, 3000.00 from 2025-10-01): v-2 (2025-06-15) = 4000.00 is NOT flagged,
    v-5 (2025-10-05) = 5900.00 and v-7 (2026-01-15) = 3500.00 ARE flagged. Books still balance.
    """
    ds = deepcopy(minimal_valid())

    def shift(d: str) -> str:
        return str(int(d) + 10000)

    for k in ("STARTINGFROM", "ENDINGAT"):
        ds["company"][k] = shift(ds["company"][k])
    for v in ds["vouchers"]:
        v["DATE"] = shift(v["DATE"])
    by_guid = {v["GUID"]: v for v in ds["vouchers"]}
    for guid, amount in (("v-2", "4000.00"), ("v-7", "3500.00")):
        entries = by_guid[guid]["ALLLEDGERENTRIES.LIST"]
        entries[0]["AMOUNT"] = f"-{amount}" if entries[0]["ISDEEMEDPOSITIVE"] == "Yes" else amount
        entries[1]["AMOUNT"] = f"-{amount}" if entries[1]["ISDEEMEDPOSITIVE"] == "Yes" else amount
    return ds


COMPANY_IDENTITY_PAN = "ABCFX1234F"  # synthetic
COMPANY_IDENTITY_GSTIN = "27ABCFX1234F1Z" + "D"  # synthetic; checksum asserted in tests


def company_identity() -> dict[str, Any]:
    """minimal_valid + PAN/GSTIN on the COMPANY record (M2 DQ017 golden variant)."""
    def m(ds):
        ds["company"]["INCOMETAXNUMBER"] = COMPANY_IDENTITY_PAN
        ds["company"]["GSTREGISTRATIONNUMBER"] = COMPANY_IDENTITY_GSTIN
    return _variant(m)


def m4_cases() -> dict[str, Any]:
    from tests.m4_dataset import m4_cases as build

    return build()


def m4_prior_year() -> dict[str, Any]:
    from tests.m4_dataset import m4_prior_year as build

    return build()


VARIANTS = {
    "m4_cases": m4_cases,
    "m4_prior_year": m4_prior_year,
    "minimal_valid": minimal_valid,
    "minimal_valid_fy2025": minimal_valid_fy2025,
    "company_identity": company_identity,
    "unbalanced_voucher": unbalanced_voucher,
    "missing_ledger_ref": missing_ledger_ref,
    "duplicate_guid": duplicate_guid,
    "out_of_period": out_of_period,
    "single_element_lists": single_element_lists,
    "edge_cases": edge_cases,
}


# =============================================================================================
# Renderers
# =============================================================================================
_ROOT_TAGS = (
    ("company", "COMPANY"), ("groups", "GROUP"), ("ledgers", "LEDGER"),
    ("voucher_types", "VOUCHERTYPE"), ("cost_centres", "COSTCENTRE"),
    ("stock_items", "STOCKITEM"), ("vouchers", "VOUCHER"),
)


def messages(ds: dict[str, Any]) -> list[tuple[str, Payload]]:
    """Dataset → ordered ``[(TAG, payload), …]`` (one TALLYMESSAGE each)."""
    out: list[tuple[str, Payload]] = []
    for key, tag in _ROOT_TAGS:
        items = ds.get(key)
        if items is None:
            continue
        for item in (items if isinstance(items, list) else [items]):
            out.append((tag, item))
    return out


def _xml_children(payload: Payload, indent: int, skip: tuple[str, ...] = ()) -> str:
    pad = "  " * indent
    parts: list[str] = []
    for key, val in payload.items():
        if key in skip:
            continue
        for item in (val if isinstance(val, list) else [val]):
            if isinstance(item, dict):
                parts.append(f"{pad}<{key}>\n{_xml_children(item, indent + 1)}{pad}</{key}>\n")
            else:
                parts.append(f"{pad}<{key}>{escape(str(item))}</{key}>\n")
    return "".join(parts)


def render_xml(ds: dict[str, Any], encoding: str = "utf-8") -> bytes:
    lines = [f'<?xml version="1.0" encoding="{encoding}"?>\n<ENVELOPE>\n <HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER>\n'
             " <BODY>\n  <DATA>\n   <TALLYMESSAGE xmlns:UDF=\"TallyUDF\">\n"]
    first = True
    for tag, payload in messages(ds):
        if not first:
            lines.append('   <TALLYMESSAGE xmlns:UDF="TallyUDF">\n')
        first = False
        name_attr = f" NAME={quoteattr(payload['NAME'])}" if "NAME" in payload else ""
        lines.append(f"    <{tag}{name_attr}>\n{_xml_children(payload, 5, skip=('NAME',))}    </{tag}>\n   </TALLYMESSAGE>\n")
    if first:
        lines.append("   </TALLYMESSAGE>\n")
    lines.append("  </DATA>\n </BODY>\n</ENVELOPE>\n")
    return "".join(lines).encode(encoding)


def render_json(ds: dict[str, Any]) -> bytes:
    msgs = [{tag: payload} for tag, payload in messages(ds)]
    doc = {"ENVELOPE": {"BODY": {"DATA": {"TALLYMESSAGE": msgs if len(msgs) != 1 else msgs[0]}}}}
    return json.dumps(doc, indent=1, ensure_ascii=False).encode("utf-8")


def new_uuid() -> uuid.UUID:
    return uuid.uuid4()
