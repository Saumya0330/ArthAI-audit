"""Read-only drill-down queries (M4 section 9). Not run-pinned: they read the engagement's ACTIVE
snapshot (or an explicit ``snapshot_id`` of the same engagement) and reuse ``app.m4.queries`` so every
figure agrees with the stage outputs. Money leaves this module as plain decimal strings.

Ordering is the original Tally order: (voucher_date, source_seq, line_no).
"""
from __future__ import annotations

import base64
import csv
import io
import json
import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.aggregate_builder import split_net
from app.m4 import queries
from app.models.canonical import Ledger, StockItem
from app.models.source import DataSnapshot
from app.models.staging import SourceRecord
from app.models.tenancy import Engagement
from app.services import scope, snapshot_service
from app.services.errors import InvalidRequestError, NotFoundError

ZERO = Decimal("0")
MAX_LIMIT = 500
_LAST_SEQ = 2147483647  # voucher without a source seq sorts last


def s(x: Decimal | None) -> str | None:
    """Money / quantity as a plain decimal string (never a float)."""
    if x is None:
        return None
    if x.as_tuple().exponent > -2:  # money: always two places (0 -> 0.00); quantities keep their 4 places
        x = x.quantize(Decimal("0.01"))
    return format(x, "f")


def side(net: Decimal) -> str:
    return "Dr" if net > 0 else "Cr" if net < 0 else ""


def clamp_limit(limit: int | None, default: int = 100) -> int:
    return max(1, min(limit or default, MAX_LIMIT))


# ------------------------------------------------------------------------------ cursors
def encode_cursor(payload: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode()


def decode_cursor(cursor: str | None) -> dict[str, Any] | None:
    if not cursor:
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        if not isinstance(data, dict):
            raise ValueError
        return data
    except Exception:  # noqa: BLE001 - any malformed cursor is a client error
        raise InvalidRequestError("Invalid cursor") from None


# ------------------------------------------------------------------------------ scoping
async def resolve(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, snapshot_id: uuid.UUID | None = None
                  ) -> tuple[Engagement, DataSnapshot]:
    eng = await scope.get_engagement(db, engagement_id, firm_id)
    if snapshot_id is not None:
        snap = await db.get(DataSnapshot, snapshot_id)
        if snap is None or snap.engagement_id != eng.id:
            raise NotFoundError("Snapshot not found")
        return eng, snap
    snap = await snapshot_service.get_active_snapshot(db, eng.id)
    if snap is None:
        raise NotFoundError("The engagement has no active snapshot")
    return eng, snap


async def _ledger(db: AsyncSession, snapshot_id: uuid.UUID, ledger_id: uuid.UUID) -> Ledger:
    led = await db.get(Ledger, ledger_id)
    if led is None or led.snapshot_id != snapshot_id:
        raise NotFoundError("Ledger not found")
    return led


def _tb_dict(r: queries.TbRow, path: str | None = None) -> dict[str, Any]:
    return {
        "ledger_id": str(r.ledger_id), "ledger_name": r.name, "group_id": str(r.group_id), "group_name": r.group_name,
        "group_path": path, "nature": r.nature, "is_bill_wise": bool(r.is_bill_wise),
        "opening_debit": s(r.opening_debit), "opening_credit": s(r.opening_credit),
        "period_debit": s(r.period_debit), "period_credit": s(r.period_credit),
        "closing_debit": s(r.closing_debit), "closing_credit": s(r.closing_credit),
        "voucher_count": r.voucher_count, "last_voucher_date": r.last_voucher_date.isoformat() if r.last_voucher_date else None}


# ------------------------------------------------------------------------------ groups
async def group_tree(db: AsyncSession, snapshot_id: uuid.UUID, *, include_optional: bool, include_cancelled: bool) -> dict[str, Any]:
    groups = await queries.group_infos(db, snapshot_id)
    rows = await queries.ledger_tb(db, snapshot_id, include_optional=include_optional, include_cancelled=include_cancelled)
    own: dict[uuid.UUID, list[queries.TbRow]] = {}
    for r in rows:
        own.setdefault(r.group_id, []).append(r)
    children: dict[uuid.UUID | None, list[uuid.UUID]] = {}
    for g in groups.values():
        children.setdefault(g.parent_id if g.parent_id in groups else None, []).append(g.id)

    def build(gid: uuid.UUID) -> dict[str, Any]:
        g = groups[gid]
        kids = [build(c) for c in sorted(children.get(gid, []), key=lambda i: groups[i].key)]
        mine = own.get(gid, [])
        o = sum((r.opening_net for r in mine), ZERO) + sum((k["_o"] for k in kids), ZERO)
        d = sum((r.period_debit for r in mine), ZERO) + sum((k["_d"] for k in kids), ZERO)
        c = sum((r.period_credit for r in mine), ZERO) + sum((k["_c"] for k in kids), ZERO)
        node = {"group_id": str(g.id), "name": g.name, "nature": g.nature, "path": g.path, "ledger_count": len(mine) + sum(k["ledger_count"] for k in kids),
                "opening_debit": s(split_net(o)[0]), "opening_credit": s(split_net(o)[1]), "period_debit": s(d), "period_credit": s(c),
                "closing_debit": s(split_net(o + d - c)[0]), "closing_credit": s(split_net(o + d - c)[1]), "children": kids}
        node["_o"], node["_d"], node["_c"] = o, d, c
        return node

    roots = [build(g) for g in sorted(children.get(None, []), key=lambda i: groups[i].key)]

    def strip(n: dict[str, Any]) -> None:
        for k in ("_o", "_d", "_c"):
            n.pop(k, None)
        for ch in n["children"]:
            strip(ch)

    for r in roots:
        strip(r)
    return {"snapshot_id": str(snapshot_id), "groups": roots}


# ------------------------------------------------------------------------------ ledgers
async def ledger_page(db: AsyncSession, snapshot_id: uuid.UUID, *, search: str | None, group_id: uuid.UUID | None,
                      nature: str | None, nonzero: bool, limit: int, offset: int, include_optional: bool, include_cancelled: bool
                      ) -> dict[str, Any]:
    group_ids = None
    if group_id is not None:
        groups = await queries.group_infos(db, snapshot_id)
        if group_id not in groups:
            raise NotFoundError("Group not found")
        group_ids = {g for g in groups if _under(groups, g, group_id)}
    rows = await queries.ledger_tb(db, snapshot_id, include_optional=include_optional, include_cancelled=include_cancelled,
                                   group_ids=group_ids, search=search, nature=nature)
    groups = await queries.group_infos(db, snapshot_id)
    if nonzero:
        rows = [r for r in rows if r.closing_net != 0 or r.opening_net != 0 or r.period_debit != 0 or r.period_credit != 0]
    page = rows[offset: offset + limit]
    return {"items": [_tb_dict(r, groups[r.group_id].path if r.group_id in groups else None) for r in page],
            "total": len(rows), "limit": limit, "offset": offset}


def _under(groups: dict, gid: uuid.UUID, ancestor: uuid.UUID) -> bool:
    seen = 0
    while gid is not None and seen < 100:
        if gid == ancestor:
            return True
        gid = groups[gid].parent_id if gid in groups else None
        seen += 1
    return False


async def ledger_detail(db: AsyncSession, snapshot_id: uuid.UUID, ledger_id: uuid.UUID, *, include_optional: bool, include_cancelled: bool
                        ) -> dict[str, Any]:
    led = await _ledger(db, snapshot_id, ledger_id)
    (row,) = await queries.ledger_tb(db, snapshot_id, include_optional=include_optional, include_cancelled=include_cancelled, ledger_ids={ledger_id})
    groups = await queries.group_infos(db, snapshot_id)
    months = (await db.execute(text(f"""
        SELECT to_char(date_trunc('month', v.voucher_date), 'YYYY-MM') AS month, SUM(vl.debit) AS d, SUM(vl.credit) AS c
        FROM voucher_line vl JOIN voucher v ON v.id = vl.voucher_id
        WHERE {queries.population_sql('v', include_optional=include_optional, include_cancelled=include_cancelled)} AND vl.ledger_id = :lid
        GROUP BY 1 ORDER BY 1"""), {"snapshot_id": snapshot_id, "lid": ledger_id})).all()
    running, summary = row.opening_net, []
    for m in months:
        running += m.d - m.c
        summary.append({"month": m.month, "debit": s(m.d), "credit": s(m.c), "closing_net": s(running), "closing_side": side(running)})
    return {
        "ledger": {"ledger_id": str(led.id), "name": led.name, "group_path": groups[led.group_id].path if led.group_id in groups else None,
                   "pan": led.pan, "gstin": led.gstin, "state": led.state, "is_bill_wise": bool(led.is_bill_wise),
                   "credit_period_days": led.credit_period_days, "source_record_id": str(led.source_record_id) if led.source_record_id else None,
                   "attrs": led.attrs or {}},
        "totals": _tb_dict(row, groups[row.group_id].path if row.group_id in groups else None), "monthly": summary}


# ------------------------------------------------------------------------------ statement
_STATEMENT_SQL = """
WITH lines AS (
    SELECT vl.id AS line_id, vl.line_no, vl.debit, vl.credit, v.id AS voucher_id, v.voucher_date AS day, v.voucher_number AS number,
           vt.name AS vtype, v.narration, v.is_cancelled, v.is_optional, v.is_post_dated, v.in_period,
           ROW_NUMBER() OVER w AS rn,
           :opening + SUM(vl.debit - vl.credit) OVER (w ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS running
    FROM voucher_line vl JOIN voucher v ON v.id = vl.voucher_id JOIN voucher_type vt ON vt.id = v.voucher_type_id
    LEFT JOIN source_record sr ON sr.id = v.source_record_id
    WHERE {pop} AND vl.ledger_id = :lid
    WINDOW w AS (ORDER BY v.voucher_date, COALESCE(sr.source_seq, %d), v.id, vl.line_no)),
page AS (
    SELECT * FROM lines WHERE (CAST(:dfrom AS date) IS NULL OR day >= :dfrom) AND (CAST(:dto AS date) IS NULL OR day <= :dto)
      AND rn > :after ORDER BY rn LIMIT :lim)
SELECT page.*,
       (SELECT array_agg(DISTINCT l2.name ORDER BY l2.name) FROM voucher_line vl2 JOIN ledger l2 ON l2.id = vl2.ledger_id
         WHERE vl2.voucher_id = page.voucher_id AND vl2.ledger_id <> :lid) AS counters
FROM page ORDER BY page.rn""" % _LAST_SEQ  # counter ledgers are looked up for the returned page only


def _flags(r: Any) -> list[str]:
    out = []
    if r.is_cancelled:
        out.append("cancelled")
    if r.is_optional:
        out.append("optional")
    if r.is_post_dated:
        out.append("post_dated")
    if not r.in_period:
        out.append("out_of_period")
    return out


async def statement(db: AsyncSession, snapshot_id: uuid.UUID, ledger_id: uuid.UUID, *, date_from: date | None, date_to: date | None,
                    cursor: str | None, limit: int, include_optional: bool, include_cancelled: bool) -> dict[str, Any]:
    led = await _ledger(db, snapshot_id, ledger_id)
    opening = led.opening_debit - led.opening_credit
    after = (decode_cursor(cursor) or {}).get("rn", 0)
    if not isinstance(after, int) or after < 0:
        raise InvalidRequestError("Invalid cursor")
    pop = queries.population_sql("v", include_optional=include_optional, include_cancelled=include_cancelled)
    rows = (await db.execute(text(_STATEMENT_SQL.format(pop=pop)), {
        "snapshot_id": snapshot_id, "lid": ledger_id, "opening": opening, "dfrom": date_from, "dto": date_to, "after": after, "lim": limit + 1})).all()
    more = len(rows) > limit
    rows = rows[:limit]
    items = [{"voucher_id": str(r.voucher_id), "date": r.day.isoformat(), "voucher_type": r.vtype, "number": r.number,
              "counter_ledgers": r.counters or [], "narration": r.narration, "debit": s(r.debit), "credit": s(r.credit),
              "running_balance": s(abs(r.running)), "running_side": side(r.running), "flags": _flags(r)} for r in rows]
    return {"ledger_id": str(ledger_id), "opening_balance": s(abs(opening)), "opening_side": side(opening), "items": items,
            "next_cursor": encode_cursor({"rn": rows[-1].rn}) if more and rows else None}


def to_csv(header: list[str], rows: list[list[Any]]) -> bytes:
    buf = io.StringIO(newline="")
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")  # BOM so Excel reads UTF-8


async def statement_csv(db: AsyncSession, snapshot_id: uuid.UUID, ledger_id: uuid.UUID, **kw: Any) -> bytes:
    rows, cursor = [], None
    while True:
        page = await statement(db, snapshot_id, ledger_id, cursor=cursor, limit=MAX_LIMIT, **kw)
        rows += [[i["date"], i["voucher_type"], i["number"], "; ".join(i["counter_ledgers"]), i["narration"] or "", i["debit"], i["credit"],
                  i["running_balance"], i["running_side"]] for i in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    return to_csv(["date", "voucher_type", "number", "counter_ledgers", "narration", "debit", "credit", "running_balance", "running_side"], rows)


# ------------------------------------------------------------------------------ voucher register
_FLAG_NAMES = {"cancelled", "optional", "post_dated", "out_of_period"}


async def voucher_register(db: AsyncSession, snapshot_id: uuid.UUID, *, vtype: str | None, date_from: date | None, date_to: date | None,
                           ledger_id: uuid.UUID | None, min_amount: Decimal | None, max_amount: Decimal | None, narration: str | None,
                           flags: str | None, cursor: str | None, limit: int, include_optional: bool, include_cancelled: bool
                           ) -> dict[str, Any]:
    wanted = {f.strip() for f in (flags or "").split(",") if f.strip()}
    if wanted - _FLAG_NAMES:
        raise InvalidRequestError(f"flags must be among {sorted(_FLAG_NAMES)}")
    where = ["v.snapshot_id = :snapshot_id"]
    params: dict[str, Any] = {"snapshot_id": snapshot_id, "lim": limit + 1}
    where.append("v.in_period = false" if "out_of_period" in wanted else "v.in_period = true")
    if "cancelled" in wanted:
        where.append("v.is_cancelled = true")
    elif not include_cancelled:
        where.append("v.is_cancelled = false")
    if "optional" in wanted:
        where.append("v.is_optional = true")
    elif not include_optional:
        where.append("v.is_optional = false")
    if "post_dated" in wanted:
        where.append("v.is_post_dated = true")
    if vtype:
        where.append("vt.name = :vtype")
        params["vtype"] = vtype
    if date_from:
        where.append("v.voucher_date >= :dfrom")
        params["dfrom"] = date_from
    if date_to:
        where.append("v.voucher_date <= :dto")
        params["dto"] = date_to
    if ledger_id:
        where.append("EXISTS (SELECT 1 FROM voucher_line x WHERE x.voucher_id = v.id AND x.ledger_id = :lid)")
        params["lid"] = ledger_id
    if narration and narration.strip():
        where.append("v.narration ILIKE :narr ESCAPE '\\'")
        params["narr"] = "%" + narration.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    having = []
    if min_amount is not None:
        having.append("SUM(vl.debit) >= :minamt")
        params["minamt"] = min_amount
    if max_amount is not None:
        having.append("SUM(vl.debit) <= :maxamt")
        params["maxamt"] = max_amount
    cur = decode_cursor(cursor)
    seq = f"COALESCE(sr.source_seq, {_LAST_SEQ})"
    if cur:
        try:
            params.update(cd=date.fromisoformat(cur["d"]), cs=int(cur["s"]), cid=uuid.UUID(cur["i"]))
        except (KeyError, ValueError, TypeError):
            raise InvalidRequestError("Invalid cursor") from None
        where.append(f"(v.voucher_date, {seq}, v.id) > (:cd, :cs, :cid)")
    sql = f"""
        SELECT v.id, v.voucher_date AS day, v.voucher_number AS number, vt.name AS vtype, v.narration, v.is_cancelled, v.is_optional,
               v.is_post_dated, v.in_period, {seq} AS seq, SUM(vl.debit) AS amount, p.name AS party
        FROM voucher v JOIN voucher_type vt ON vt.id = v.voucher_type_id JOIN voucher_line vl ON vl.voucher_id = v.id
        LEFT JOIN source_record sr ON sr.id = v.source_record_id LEFT JOIN ledger p ON p.id = v.party_ledger_id
        WHERE {' AND '.join(where)} GROUP BY v.id, vt.name, sr.source_seq, p.name
        {('HAVING ' + ' AND '.join(having)) if having else ''}
        ORDER BY v.voucher_date, {seq}, v.id LIMIT :lim"""
    rows = (await db.execute(text(sql), params)).all()
    more = len(rows) > limit
    rows = rows[:limit]
    items = [{"voucher_id": str(r.id), "date": r.day.isoformat(), "voucher_type": r.vtype, "number": r.number, "party": r.party,
              "narration": r.narration, "amount": s(r.amount), "flags": _flags(r)} for r in rows]
    nxt = encode_cursor({"d": rows[-1].day.isoformat(), "s": rows[-1].seq, "i": str(rows[-1].id)}) if more and rows else None
    return {"items": items, "next_cursor": nxt}


async def voucher_register_csv(db: AsyncSession, snapshot_id: uuid.UUID, **kw: Any) -> bytes:
    rows, cursor = [], None
    while True:
        page = await voucher_register(db, snapshot_id, cursor=cursor, limit=MAX_LIMIT, **kw)
        rows += [[i["date"], i["voucher_type"], i["number"], i["party"] or "", i["narration"] or "", i["amount"], ",".join(i["flags"])] for i in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    return to_csv(["date", "voucher_type", "number", "party", "narration", "amount", "flags"], rows)


# ------------------------------------------------------------------------------ voucher detail / source record
async def voucher_detail(db: AsyncSession, snapshot_id: uuid.UUID, voucher_id: uuid.UUID) -> dict[str, Any]:
    head = (await db.execute(text("""
        SELECT v.*, vt.name AS vtype, p.name AS party FROM voucher v JOIN voucher_type vt ON vt.id = v.voucher_type_id
        LEFT JOIN ledger p ON p.id = v.party_ledger_id WHERE v.id = :id AND v.snapshot_id = :sid"""), {"id": voucher_id, "sid": snapshot_id})).first()
    if head is None:
        raise NotFoundError("Voucher not found")
    lines = (await db.execute(text("""
        SELECT vl.id, vl.line_no, vl.debit, vl.credit, vl.is_party_line, vl.attrs, l.id AS ledger_id, l.name AS ledger, cc.name AS cost_centre
        FROM voucher_line vl JOIN ledger l ON l.id = vl.ledger_id LEFT JOIN cost_centre cc ON cc.id = vl.cost_centre_id
        WHERE vl.voucher_id = :id ORDER BY vl.line_no"""), {"id": voucher_id})).all()
    bills = (await db.execute(text("""
        SELECT ba.voucher_line_id, ba.bill_name, ba.bill_type, ba.amount, ba.credit_period_days FROM bill_allocation ba
        JOIN voucher_line vl ON vl.id = ba.voucher_line_id WHERE vl.voucher_id = :id ORDER BY vl.line_no, ba.bill_name"""), {"id": voucher_id})).all()
    inv = (await db.execute(text("""
        SELECT vil.line_no, vil.qty, vil.rate, vil.amount, vil.godown, vil.batch, vil.attrs, si.name AS item
        FROM voucher_inventory_line vil LEFT JOIN stock_item si ON si.id = vil.stock_item_id WHERE vil.voucher_id = :id ORDER BY vil.line_no"""),
        {"id": voucher_id})).all()
    return {
        "voucher_id": str(head.id), "date": head.voucher_date.isoformat(), "voucher_type": head.vtype, "number": head.voucher_number,
        "party": head.party, "narration": head.narration, "reference": head.reference, "tally_guid": head.tally_guid,
        "alter_id": head.tally_alter_id, "entered_by": head.entered_by, "altered_by": head.altered_by, "flags": _flags(head),
        "source_record_id": str(head.source_record_id) if head.source_record_id else None,
        "lines": [{"line_no": ln.line_no, "ledger_id": str(ln.ledger_id), "ledger": ln.ledger, "debit": s(ln.debit), "credit": s(ln.credit),
                   "is_party_line": bool(ln.is_party_line), "cost_centre": ln.cost_centre,
                   "cost_centres": (ln.attrs or {}).get("cost_centres", [])} for ln in lines],
        "bill_allocations": [{"line_id": str(b.voucher_line_id), "bill_name": b.bill_name, "bill_type": b.bill_type, "amount": s(b.amount),
                              "credit_period_days": b.credit_period_days} for b in bills],
        "inventory_lines": [{"line_no": i.line_no, "item": i.item, "qty": s(i.qty), "rate": s(i.rate), "amount": s(i.amount),
                             "godown": i.godown, "batch": i.batch, "side": (i.attrs or {}).get("side")} for i in inv]}


async def source_record(db: AsyncSession, snapshot_id: uuid.UUID, source_record_id: uuid.UUID) -> dict[str, Any]:
    """Raw parsed payload, only for records the snapshot's own canonical rows came from."""
    rec = await db.get(SourceRecord, source_record_id)
    owned = rec is not None and (await db.execute(text("""
        SELECT 1 FROM (SELECT source_record_id FROM voucher WHERE snapshot_id = :sid UNION ALL SELECT source_record_id FROM ledger WHERE snapshot_id = :sid
                       UNION ALL SELECT source_record_id FROM stock_item WHERE snapshot_id = :sid) t WHERE source_record_id = :rid LIMIT 1"""),
        {"sid": snapshot_id, "rid": source_record_id})).first() is not None
    if not owned:
        raise NotFoundError("Source record not found")
    return {"source_record_id": str(rec.id), "record_type": rec.record_type, "source_key": rec.source_key, "source_seq": rec.source_seq,
            "payload": rec.payload, "payload_sha256": rec.payload_sha256}


# ------------------------------------------------------------------------------ stock items
async def stock_items(db: AsyncSession, snapshot_id: uuid.UUID, search: str | None) -> dict[str, Any]:
    stmt = select(StockItem).where(StockItem.snapshot_id == snapshot_id).order_by(StockItem.name)
    items = [i for i in (await db.execute(stmt)).scalars() if not search or search.strip().casefold() in i.name.casefold()]
    moves = {r.stock_item_id: r for r in (await db.execute(text(f"""
        SELECT vil.stock_item_id,
               COALESCE(SUM(CASE WHEN vil.attrs ->> 'side' = 'debit' THEN ABS(vil.qty) END), 0) AS inq,
               COALESCE(SUM(CASE WHEN vil.attrs ->> 'side' = 'credit' THEN ABS(vil.qty) END), 0) AS outq
        FROM voucher_inventory_line vil JOIN voucher v ON v.id = vil.voucher_id
        WHERE {queries.population_sql('v')} AND vil.stock_item_id IS NOT NULL GROUP BY vil.stock_item_id"""), {"snapshot_id": snapshot_id})).all()}
    out = []
    for i in items:
        m = moves.get(i.id)
        inq, outq = (m.inq, m.outq) if m else (ZERO, ZERO)
        out.append({"stock_item_id": str(i.id), "name": i.name, "unit": i.unit, "opening_qty": s(i.opening_qty), "opening_value": s(i.opening_value),
                    "inward_qty": s(inq), "outward_qty": s(outq), "closing_qty": s((i.opening_qty or ZERO) + inq - outq)})
    return {"items": out}
