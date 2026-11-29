"""Write canonical tables from staged ``source_record`` rows under one ``snapshot_id``.

Each loader reads one record type from staging (keyset-paginated, constant memory), resolves
references through ``ReferenceMaps``, normalises values, bulk-inserts, and reports problems to
the ``IssueCollector``.  Loaders MUST run in the order given by ``load_all`` (plan §6.4).

Pattern deviations from the plan's pseudocode (all deliberate, see README "Design notes"):
  * UUIDs are generated client-side so maps can be filled before the rows are flushed.
  * Loaders take a ``LoadContext`` instead of ``(job_id, snapshot_id, maps, db)``.
  * Rows go in through ``bulk_insert`` (multi-row INSERT) rather than ORM ``add_all``.
"""
from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.bulk import bulk_insert
from app.ingestion.context import IssueCollector
from app.ingestion.normalizers import (
    ZERO,
    as_list,
    clean_text,
    convert_tally_amount,
    extract_extra_attrs,
    is_valid_amount,
    normalize_name_key,
    parse_quantity,
    parse_tally_boolean,
    parse_tally_date,
    safe_int,
)
from app.ingestion.reference_resolver import (
    CYCLE,
    MISSING_PARENT,
    ReferenceMaps,
    inherit_nature,
    order_hierarchy,
)
from app.ingestion.tally_defaults import (
    DEFAULT_GROUPS,
    DEFAULT_VOUCHER_TYPES,
    PRIMARY_PARENT_NAMES,
)
from app.models.canonical import (
    BillAllocation,
    CostCentre,
    Ledger,
    LedgerGroup,
    StockItem,
    Voucher,
    VoucherInventoryLine,
    VoucherLine,
    VoucherType,
)
from app.models.staging import SourceRecord
from app.quality.codes import DQCode, Severity

# ---------------------------------------------------------------------------------------------
# Known payload fields (anything else goes to ``attrs``)
# ---------------------------------------------------------------------------------------------
GROUP_KNOWN_FIELDS = frozenset({"NAME", "PARENT", "ISREVENUE", "GUID", "REMOTEID", "RESERVEDNAME"})
LEDGER_KNOWN_FIELDS = frozenset({
    "NAME", "PARENT", "OPENINGBALANCE", "ISDEEMEDPOSITIVE", "INCOMETAXNUMBER", "PARTYGSTIN",
    "GSTIN", "LEDSTATENAME", "ISBILLWISEON", "CREDITPERIOD", "GUID", "REMOTEID", "RESERVEDNAME",
    "BANKDETAILS.LIST", "TAXTYPE", "DEDUCTEETYPE",
})
STOCK_KNOWN_FIELDS = frozenset({
    "NAME", "BASEUNITS", "OPENINGBALANCE", "OPENINGVALUE", "HSNCODE", "GSTRATE", "GUID",
    "REMOTEID", "RESERVEDNAME",
})
VOUCHER_KNOWN_FIELDS = frozenset({
    "GUID", "REMOTEID", "MASTERID", "ALTERID", "VOUCHERTYPENAME", "VOUCHERNUMBER", "DATE",
    "EFFECTIVEDATE", "REFERENCE", "REFERENCEDATE", "NARRATION", "PARTYLEDGERNAME", "ISCANCELLED",
    "ISOPTIONAL", "ISPOSTDATED", "ENTEREDBY", "ALTEREDBY", "ALLLEDGERENTRIES.LIST",
    "LEDGERENTRIES.LIST", "ALLINVENTORYENTRIES.LIST", "INVENTORYENTRIES.LIST",
})

LEDGER_ENTRY_KEYS = ("ALLLEDGERENTRIES.LIST", "LEDGERENTRIES.LIST")
INVENTORY_ENTRY_KEYS = ("ALLINVENTORYENTRIES.LIST", "INVENTORYENTRIES.LIST")

BILL_TYPE_MAP = {
    "new ref": "new_ref",
    "agst ref": "against_ref",
    "advance": "advance",
    "on account": "on_account",
}


@dataclass
class LoadContext:
    job_id: uuid.UUID
    snapshot_id: uuid.UUID
    db: AsyncSession
    collector: IssueCollector
    fy_start: date
    fy_end: date
    maps: ReferenceMaps = field(default_factory=ReferenceMaps)
    batch_size: int = field(default_factory=lambda: settings.ingestion_chunk_size)


async def iter_source_records(
    db: AsyncSession, job_id: uuid.UUID, record_type: str, batch_size: int = 2000
) -> AsyncIterator[list[SourceRecord]]:
    """Keyset-paginated read of staged records (safe to interleave with other statements)."""
    last_seq = -1
    while True:
        result = await db.execute(
            select(SourceRecord)
            .where(
                SourceRecord.job_id == job_id,
                SourceRecord.record_type == record_type,
                SourceRecord.source_seq > last_seq,
            )
            .order_by(SourceRecord.source_seq)
            .limit(batch_size)
        )
        rows = list(result.scalars().all())
        if not rows:
            return
        last_seq = rows[-1].source_seq if rows[-1].source_seq is not None else last_seq + 1
        yield rows
        for row in rows:
            db.expunge(row)


def _name_of(payload: dict) -> str | None:
    return clean_text(payload.get("NAME"))


def _parent_key(parent_name: str | None) -> str | None:
    if parent_name is None:
        return None
    key = normalize_name_key(parent_name)
    return None if key in PRIMARY_PARENT_NAMES else key


# ---------------------------------------------------------------------------------------------
# 4a. Groups
# ---------------------------------------------------------------------------------------------
async def load_groups(ctx: LoadContext) -> dict[str, uuid.UUID]:
    default_nature = {normalize_name_key(n): nat for n, _p, nat in DEFAULT_GROUPS}
    entries: dict[str, dict[str, Any]] = {}

    async for batch in iter_source_records(ctx.db, ctx.job_id, "group"):
        for sr in batch:
            payload = sr.payload
            name = _name_of(payload)
            if not name:
                ctx.collector.add(
                    DQCode.DQ005, "Group record without a NAME was skipped.",
                    source_record_id=sr.id, context={"field": "NAME"},
                )
                continue
            key = normalize_name_key(name)
            if key in entries:
                ctx.collector.add(
                    DQCode.DQ015, f"Duplicate group name '{name}'; the first definition is used.",
                    severity=Severity.WARNING, source_record_id=sr.id,
                    context={"name": name},
                )
                continue
            entries[key] = {
                "name": name,
                "parent_name": clean_text(payload.get("PARENT")),
                "parent_key": _parent_key(clean_text(payload.get("PARENT"))),
                "sr_id": sr.id,
                "payload": payload,
                "synthetic": False,
            }

    # Reserved Tally groups the export did not spell out.
    for name, parent, _nature in DEFAULT_GROUPS:
        key = normalize_name_key(name)
        if key not in entries:
            entries[key] = {
                "name": name, "parent_name": parent,
                "parent_key": normalize_name_key(parent) if parent else None,
                "sr_id": None, "payload": {}, "synthetic": True,
            }

    parents = {k: e["parent_key"] for k, e in entries.items()}
    ordered, errors = order_hierarchy(parents)

    for key, reason in errors.items():
        e = entries[key]
        if reason == MISSING_PARENT:
            msg = f"Group '{e['name']}' references unknown parent group '{e['parent_name']}'."
        elif reason == CYCLE:
            msg = f"Group '{e['name']}' is part of a parent-group cycle."
        else:
            msg = f"Group '{e['name']}' was skipped because an ancestor group is invalid."
        ctx.collector.add(
            DQCode.DQ005, msg, source_record_id=e["sr_id"],
            context={"unresolved_name": e["parent_name"], "field": "PARENT", "reason": reason},
        )

    own_nature = {k: default_nature.get(k) for k in entries}
    rows: list[dict[str, Any]] = []
    for key in ordered:
        e = entries[key]
        gid = uuid.uuid4()
        ctx.maps.groups[key] = gid
        nature = inherit_nature(key, parents, own_nature)
        ctx.maps.group_nature[gid] = nature
        is_rev_raw = e["payload"].get("ISREVENUE")
        is_revenue = (
            parse_tally_boolean(is_rev_raw) if is_rev_raw not in (None, "")
            else (nature in ("income", "expense") if nature else None)
        )
        attrs = extract_extra_attrs(e["payload"], GROUP_KNOWN_FIELDS)
        if e["synthetic"]:
            attrs = {"synthetic": True}
        rows.append({
            "id": gid,
            "snapshot_id": ctx.snapshot_id,
            "source_record_id": e["sr_id"],
            "name": e["name"],
            "name_key": key,
            "parent_id": ctx.maps.groups[e["parent_key"]] if e["parent_key"] else None,
            "nature": nature,
            "is_revenue": is_revenue,
            "attrs": attrs,
        })
    await bulk_insert(ctx.db, LedgerGroup, rows)  # depth-ordered: parents land first
    await ctx.db.flush()
    return ctx.maps.groups


# ---------------------------------------------------------------------------------------------
# 4b. Ledgers
# ---------------------------------------------------------------------------------------------
async def load_ledgers(ctx: LoadContext) -> dict[str, uuid.UUID]:
    rows: list[dict[str, Any]] = []

    async for batch in iter_source_records(ctx.db, ctx.job_id, "ledger"):
        for sr in batch:
            payload = sr.payload
            name = _name_of(payload)
            if not name:
                ctx.collector.add(
                    DQCode.DQ004, "Ledger record without a NAME was skipped.",
                    source_record_id=sr.id, context={"field": "NAME"},
                )
                continue
            name_key = normalize_name_key(name)

            parent_name = clean_text(payload.get("PARENT"))
            group_id = ctx.maps.group(parent_name)
            if group_id is None:
                ctx.collector.add(
                    DQCode.DQ005,
                    f"Ledger '{name}' references unknown group '{parent_name or ''}'.",
                    source_record_id=sr.id,
                    context={"unresolved_name": parent_name or "", "field": "PARENT"},
                )
                continue

            raw_opening = payload.get("OPENINGBALANCE")
            if not is_valid_amount(raw_opening):
                ctx.collector.add(
                    DQCode.DQ013,
                    f"Ledger '{name}' has an unparseable opening balance; treated as 0.",
                    severity=Severity.BLOCKING, source_record_id=sr.id,
                    context={"field": "OPENINGBALANCE", "raw": str(raw_opening)},
                )
            opening_debit, opening_credit = convert_tally_amount(
                raw_opening, payload.get("ISDEEMEDPOSITIVE")
            )

            if name_key in ctx.maps.ledgers:
                ctx.collector.add(
                    DQCode.DQ015,
                    f"Ledger name '{name}' appears more than once; references resolve to the first.",
                    severity=Severity.WARNING, source_record_id=sr.id,
                    context={"name": name},
                )
            ledger_id = uuid.uuid4()
            ctx.maps.ledgers.setdefault(name_key, ledger_id)

            attrs = extract_extra_attrs(payload, LEDGER_KNOWN_FIELDS) or {}
            for src, dst in (
                ("BANKDETAILS.LIST", "bank_details"),
                ("TAXTYPE", "tax_type"),
                ("DEDUCTEETYPE", "deductee_type"),
            ):
                if payload.get(src) not in (None, "", [], {}):
                    attrs[dst] = payload[src]

            rows.append({
                "id": ledger_id,
                "snapshot_id": ctx.snapshot_id,
                "source_record_id": sr.id,
                "name": name,
                "name_key": name_key,
                "group_id": group_id,
                "opening_debit": opening_debit,
                "opening_credit": opening_credit,
                "pan": clean_text(payload.get("INCOMETAXNUMBER")),
                "gstin": clean_text(payload.get("PARTYGSTIN")) or clean_text(payload.get("GSTIN")),
                "state": clean_text(payload.get("LEDSTATENAME")),
                "is_bill_wise": parse_tally_boolean(payload.get("ISBILLWISEON")),
                "credit_period_days": safe_int(payload.get("CREDITPERIOD")),
                "attrs": attrs or None,
            })
        await bulk_insert(ctx.db, Ledger, rows)
        rows.clear()
    await ctx.db.flush()
    return ctx.maps.ledgers


# ---------------------------------------------------------------------------------------------
# 4c. Voucher types
# ---------------------------------------------------------------------------------------------
async def load_voucher_types(ctx: LoadContext) -> dict[str, uuid.UUID]:
    rows: list[dict[str, Any]] = []

    def add(name: str, base_type: str) -> None:
        key = normalize_name_key(name)
        if key in ctx.maps.voucher_types:
            return
        vid = uuid.uuid4()
        ctx.maps.voucher_types[key] = vid
        rows.append({"id": vid, "snapshot_id": ctx.snapshot_id, "name": name, "base_type": base_type})

    async for batch in iter_source_records(ctx.db, ctx.job_id, "voucher_type"):
        for sr in batch:
            name = _name_of(sr.payload)
            if name:
                add(name, clean_text(sr.payload.get("PARENT")) or name)
    for name in DEFAULT_VOUCHER_TYPES:
        add(name, name)

    await bulk_insert(ctx.db, VoucherType, rows)
    await ctx.db.flush()
    return ctx.maps.voucher_types


# ---------------------------------------------------------------------------------------------
# 4d. Cost centres
# ---------------------------------------------------------------------------------------------
async def load_cost_centres(ctx: LoadContext) -> dict[str, uuid.UUID]:
    entries: dict[str, dict[str, Any]] = {}
    async for batch in iter_source_records(ctx.db, ctx.job_id, "cost_centre"):
        for sr in batch:
            name = _name_of(sr.payload)
            if not name:
                continue
            key = normalize_name_key(name)
            if key in entries:
                ctx.collector.add(
                    DQCode.DQ015, f"Duplicate cost centre '{name}'; the first definition is used.",
                    severity=Severity.WARNING, source_record_id=sr.id, context={"name": name},
                )
                continue
            parent = clean_text(sr.payload.get("PARENT"))
            entries[key] = {"name": name, "parent_name": parent, "parent_key": _parent_key(parent), "sr_id": sr.id}

    parents = {k: e["parent_key"] for k, e in entries.items()}
    ordered, errors = order_hierarchy(parents)
    for key, reason in errors.items():
        e = entries[key]
        ctx.collector.add(
            DQCode.DQ004,
            f"Cost centre '{e['name']}' skipped: parent '{e['parent_name']}' is unresolved ({reason}).",
            source_record_id=e["sr_id"],
            context={"unresolved_name": e["parent_name"], "field": "PARENT", "reason": reason},
        )

    rows = []
    for key in ordered:
        e = entries[key]
        cid = uuid.uuid4()
        ctx.maps.cost_centres[key] = cid
        rows.append({
            "id": cid, "snapshot_id": ctx.snapshot_id, "name": e["name"],
            "parent_id": ctx.maps.cost_centres[e["parent_key"]] if e["parent_key"] else None,
        })
    await bulk_insert(ctx.db, CostCentre, rows)
    await ctx.db.flush()
    return ctx.maps.cost_centres


# ---------------------------------------------------------------------------------------------
# 4e. Stock items
# ---------------------------------------------------------------------------------------------
async def load_stock_items(ctx: LoadContext) -> dict[str, uuid.UUID]:
    rows: list[dict[str, Any]] = []
    async for batch in iter_source_records(ctx.db, ctx.job_id, "stock_item"):
        for sr in batch:
            payload = sr.payload
            name = _name_of(payload)
            if not name:
                continue
            key = normalize_name_key(name)
            if key in ctx.maps.stock_items:
                ctx.collector.add(
                    DQCode.DQ015, f"Duplicate stock item '{name}'; the first definition is used.",
                    severity=Severity.WARNING, source_record_id=sr.id, context={"name": name},
                )
                continue
            sid = uuid.uuid4()
            ctx.maps.stock_items[key] = sid

            raw_value = payload.get("OPENINGVALUE")
            if not is_valid_amount(raw_value):
                ctx.collector.add(
                    DQCode.DQ013, f"Stock item '{name}' has an unparseable opening value; treated as 0.",
                    severity=Severity.BLOCKING, source_record_id=sr.id,
                    context={"field": "OPENINGVALUE", "raw": str(raw_value)},
                )
            attrs = extract_extra_attrs(payload, STOCK_KNOWN_FIELDS) or {}
            if raw_value not in (None, ""):
                attrs["raw_opening_value"] = str(raw_value)  # sign convention preserved here
            opening_value = convert_tally_amount(raw_value, "No")
            rows.append({
                "id": sid, "snapshot_id": ctx.snapshot_id, "source_record_id": sr.id,
                "name": name,
                "unit": clean_text(payload.get("BASEUNITS")),
                "opening_qty": abs(parse_quantity(payload.get("OPENINGBALANCE")) or ZERO),
                "opening_value": opening_value[0] or opening_value[1],  # magnitude
                "hsn": clean_text(payload.get("HSNCODE")),
                "gst_rate_text": clean_text(payload.get("GSTRATE")),
                "attrs": attrs or None,
            })
        await bulk_insert(ctx.db, StockItem, rows)
        rows.clear()
    await ctx.db.flush()
    return ctx.maps.stock_items


# ---------------------------------------------------------------------------------------------
# 4f. Vouchers + lines + bill allocations + inventory lines
# ---------------------------------------------------------------------------------------------
def _first_cost_centres(entry: dict) -> list[str]:
    names: list[str] = []
    for cat in as_list(entry.get("CATEGORYALLOCATIONS.LIST")):
        if not isinstance(cat, dict):
            continue
        for cc in as_list(cat.get("COSTCENTREALLOCATIONS.LIST")):
            if isinstance(cc, dict) and clean_text(cc.get("NAME")):
                names.append(clean_text(cc.get("NAME")))  # type: ignore[arg-type]
    return names


def _ledger_entries(payload: dict) -> list[dict]:
    """Ledger postings of a voucher. Postings made against a stock item's sales/purchase
    ledger live in ``ACCOUNTINGALLOCATIONS.LIST`` *inside* the inventory entries."""
    entries: list[dict] = []
    for key in LEDGER_ENTRY_KEYS:
        entries.extend(e for e in as_list(payload.get(key)) if isinstance(e, dict))
    for key in INVENTORY_ENTRY_KEYS:
        for inv in as_list(payload.get(key)):
            if isinstance(inv, dict):
                entries.extend(
                    a for a in as_list(inv.get("ACCOUNTINGALLOCATIONS.LIST")) if isinstance(a, dict)
                )
    return entries


def _inventory_entries(payload: dict) -> list[dict]:
    entries: list[dict] = []
    for key in INVENTORY_ENTRY_KEYS:
        entries.extend(e for e in as_list(payload.get(key)) if isinstance(e, dict))
    return entries


async def load_vouchers(ctx: LoadContext) -> None:
    m = ctx.maps
    c = ctx.collector

    async for batch in iter_source_records(ctx.db, ctx.job_id, "voucher", ctx.batch_size):
        v_rows: list[dict[str, Any]] = []
        l_rows: list[dict[str, Any]] = []
        b_rows: list[dict[str, Any]] = []
        i_rows: list[dict[str, Any]] = []

        for sr in batch:
            payload = sr.payload
            label = clean_text(payload.get("VOUCHERNUMBER")) or sr.source_key

            raw_date = payload.get("DATE")
            voucher_date = parse_tally_date(raw_date)
            if voucher_date is None:
                c.add(
                    DQCode.DQ013,
                    f"Voucher '{label}' has an unparseable DATE; voucher skipped.",
                    severity=Severity.BLOCKING, source_record_id=sr.id,
                    context={"field": "DATE", "raw": str(raw_date)},
                )
                continue

            vt_name = clean_text(payload.get("VOUCHERTYPENAME"))
            vtype_id = m.voucher_type(vt_name)
            if vtype_id is None:
                c.add(
                    DQCode.DQ004,
                    f"Voucher '{label}' references unknown voucher type '{vt_name or ''}'; voucher skipped.",
                    source_record_id=sr.id,
                    context={"unresolved_name": vt_name or "", "field": "VOUCHERTYPENAME"},
                )
                continue

            party_name = clean_text(payload.get("PARTYLEDGERNAME"))
            party_id = m.ledger(party_name) if party_name else None
            if party_name and party_id is None:
                c.add(
                    DQCode.DQ004,
                    f"Voucher '{label}' references unknown party ledger '{party_name}'.",
                    source_record_id=sr.id,
                    context={"unresolved_name": party_name, "field": "PARTYLEDGERNAME"},
                )
            party_key = normalize_name_key(party_name) if party_name else None

            optional_dates: dict[str, date | None] = {}
            for fld in ("EFFECTIVEDATE", "REFERENCEDATE"):
                raw = payload.get(fld)
                parsed = parse_tally_date(raw) if raw not in (None, "") else None
                if raw not in (None, "") and parsed is None:
                    c.add(
                        DQCode.DQ013, f"Voucher '{label}' has an unparseable {fld}.",
                        severity=Severity.WARNING, source_record_id=sr.id,
                        context={"field": fld, "raw": str(raw)},
                    )
                optional_dates[fld] = parsed

            voucher_id = uuid.uuid4()
            unresolved_lines = False
            line_no = 0

            # ---- ledger lines (+ bill allocations) ----
            for entry in _ledger_entries(payload):
                ledger_name = clean_text(entry.get("LEDGERNAME"))
                ledger_id = m.ledger(ledger_name)
                if ledger_id is None:
                    unresolved_lines = True
                    c.add(
                        DQCode.DQ004,
                        f"Voucher '{label}' line references unknown ledger '{ledger_name or ''}'; line skipped.",
                        source_record_id=sr.id,
                        context={"unresolved_name": ledger_name or "", "field": "LEDGERNAME"},
                    )
                    continue

                raw_amount = entry.get("AMOUNT")
                deemed = entry.get("ISDEEMEDPOSITIVE")
                if not is_valid_amount(raw_amount):
                    c.add(
                        DQCode.DQ013,
                        f"Voucher '{label}' has an unparseable line AMOUNT; treated as 0.",
                        severity=Severity.BLOCKING, source_record_id=sr.id,
                        context={"field": "AMOUNT", "raw": str(raw_amount), "ledger": ledger_name},
                    )
                debit, credit = convert_tally_amount(raw_amount, deemed)

                cc_names = _first_cost_centres(entry)
                cc_id = None
                if cc_names:
                    cc_id = m.cost_centre(cc_names[0])
                    for cc_name in cc_names:
                        if m.cost_centre(cc_name) is None:
                            c.add(
                                DQCode.DQ004,
                                f"Voucher '{label}' references unknown cost centre '{cc_name}'.",
                                source_record_id=sr.id,
                                context={"unresolved_name": cc_name, "field": "COSTCENTREALLOCATIONS"},
                            )

                line_attrs: dict[str, Any] = {}
                if entry.get("BANKALLOCATIONS.LIST"):
                    line_attrs["bank_allocations"] = entry["BANKALLOCATIONS.LIST"]
                if len(cc_names) > 1:
                    line_attrs["cost_centres"] = cc_names

                line_no += 1
                line_id = uuid.uuid4()
                is_party = parse_tally_boolean(entry.get("ISPARTYLEDGER")) or (
                    party_key is not None and ledger_name is not None
                    and normalize_name_key(ledger_name) == party_key
                )
                l_rows.append({
                    "id": line_id, "voucher_id": voucher_id, "line_no": line_no,
                    "ledger_id": ledger_id, "debit": debit, "credit": credit,
                    "is_party_line": is_party, "cost_centre_id": cc_id,
                    "attrs": line_attrs or None,
                })

                for bill in as_list(entry.get("BILLALLOCATIONS.LIST")):
                    if not isinstance(bill, dict):
                        continue
                    bill_name = clean_text(bill.get("NAME"))
                    if not bill_name:
                        continue
                    b_debit, b_credit = convert_tally_amount(bill.get("AMOUNT"), deemed)
                    raw_type = (clean_text(bill.get("BILLTYPE")) or "").lower()
                    b_rows.append({
                        "id": uuid.uuid4(), "voucher_line_id": line_id,
                        "bill_name": bill_name,
                        "bill_type": BILL_TYPE_MAP.get(raw_type, raw_type.replace(" ", "_") or "unknown"),
                        "amount": b_debit or b_credit,  # magnitude; side follows the parent line
                        "credit_period_days": safe_int(bill.get("BILLCREDITPERIOD")),
                    })

            # ---- inventory lines ----
            inv_no = 0
            for inv in _inventory_entries(payload):
                item_name = clean_text(inv.get("STOCKITEMNAME"))
                stock_id = m.stock_item(item_name) if item_name else None
                if item_name and stock_id is None:
                    c.add(
                        DQCode.DQ004,
                        f"Voucher '{label}' inventory line references unknown stock item '{item_name}'.",
                        source_record_id=sr.id,
                        context={"unresolved_name": item_name, "field": "STOCKITEMNAME"},
                    )
                batch_alloc = next(
                    (b for b in as_list(inv.get("BATCHALLOCATIONS.LIST")) if isinstance(b, dict)), {}
                )
                i_debit, i_credit = convert_tally_amount(inv.get("AMOUNT"), inv.get("ISDEEMEDPOSITIVE"))
                inv_no += 1
                i_rows.append({
                    "id": uuid.uuid4(), "voucher_id": voucher_id, "line_no": inv_no,
                    "stock_item_id": stock_id,
                    "qty": parse_quantity(inv.get("ACTUALQTY") or inv.get("BILLEDQTY")),
                    "rate": parse_quantity(inv.get("RATE")),
                    "amount": i_debit or i_credit,
                    "godown": clean_text(inv.get("GODOWNNAME")) or clean_text(batch_alloc.get("GODOWNNAME")),
                    "batch": clean_text(inv.get("BATCHNAME")) or clean_text(batch_alloc.get("BATCHNAME")),
                    "attrs": {"side": "debit" if i_debit else "credit" if i_credit else None},
                })

            in_period = ctx.fy_start <= voucher_date <= ctx.fy_end
            attrs = extract_extra_attrs(payload, VOUCHER_KNOWN_FIELDS) or {}
            if unresolved_lines:
                attrs["has_unresolved_lines"] = True

            v_rows.append({
                "id": voucher_id,
                "snapshot_id": ctx.snapshot_id,
                "source_record_id": sr.id,
                "tally_guid": clean_text(payload.get("GUID")) or clean_text(payload.get("REMOTEID")),
                "tally_master_id": clean_text(payload.get("MASTERID")),
                "tally_alter_id": safe_int(payload.get("ALTERID")),
                "voucher_type_id": vtype_id,
                "voucher_number": clean_text(payload.get("VOUCHERNUMBER")),
                "voucher_date": voucher_date,
                "effective_date": optional_dates["EFFECTIVEDATE"],
                "reference": clean_text(payload.get("REFERENCE")),
                "reference_date": optional_dates["REFERENCEDATE"],
                "narration": clean_text(payload.get("NARRATION")),
                "party_ledger_id": party_id,
                "is_cancelled": parse_tally_boolean(payload.get("ISCANCELLED")),
                "is_optional": parse_tally_boolean(payload.get("ISOPTIONAL")),
                "is_post_dated": parse_tally_boolean(payload.get("ISPOSTDATED")),
                "in_period": in_period,
                "exclusion_reason": None if in_period else "out_of_period",
                "entered_by": clean_text(payload.get("ENTEREDBY")),
                "altered_by": clean_text(payload.get("ALTEREDBY")),
                "attrs": attrs or None,
            })

        # Parents before children (FK order).
        await bulk_insert(ctx.db, Voucher, v_rows)
        await bulk_insert(ctx.db, VoucherLine, l_rows)
        await bulk_insert(ctx.db, BillAllocation, b_rows)
        await bulk_insert(ctx.db, VoucherInventoryLine, i_rows)
        await ctx.db.flush()


async def load_all(ctx: LoadContext) -> None:
    """Run every loader in the mandatory order (plan §6.4)."""
    await load_groups(ctx)
    await load_ledgers(ctx)
    await load_voucher_types(ctx)
    await load_cost_centres(ctx)
    await load_stock_items(ctx)
    await load_vouchers(ctx)


__all__ = [
    "LoadContext", "iter_source_records", "load_all", "load_groups", "load_ledgers",
    "load_voucher_types", "load_cost_centres", "load_stock_items", "load_vouchers",
]
