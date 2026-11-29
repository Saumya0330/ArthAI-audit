"""Control totals: the numbers an auditor reconciles against Tally, plus a content hash that
proves two ingestions produced identical canonical data.

Definitions
  * voucher_by_type / min,max date .......... ALL vouchers in the snapshot
  * voucher_normal .......................... in period, not cancelled / optional / post-dated
  * voucher_cancelled/optional/post_dated ... flag counts (not mutually exclusive)
  * total_debit/credit, *_by_type ........... lines of in-period, non-cancelled vouchers
  * opening/closing/tb totals ............... annual ``FY`` rows of ledger_period_balance
"""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.aggregate_builder import ANNUAL_PERIOD_KEY
from app.ingestion.staging import count_staged_by_type


@dataclass
class ControlTotals:
    # Record counts
    record_counts: dict[str, int]
    parsed_vs_stored: dict[str, tuple[int, int]]

    # Voucher splits
    voucher_by_type: dict[str, int]
    voucher_normal: int
    voucher_cancelled: int
    voucher_optional: int
    voucher_post_dated: int
    voucher_out_of_period: int

    # Amount totals
    total_debit: Decimal
    total_credit: Decimal
    debit_by_type: dict[str, Decimal]
    credit_by_type: dict[str, Decimal]

    # Balance totals
    opening_debit_total: Decimal
    opening_credit_total: Decimal
    closing_debit_total: Decimal
    closing_credit_total: Decimal

    # Trial balance
    tb_debit: Decimal
    tb_credit: Decimal
    tb_net: Decimal  # must be zero

    # Metadata
    min_voucher_date: date | None
    max_voucher_date: date | None
    distinct_ledgers_used: int
    canonical_content_hash: str  # SHA256 for reproducibility

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe form (Decimal → str, date → ISO, tuple → list) for the JSONB column."""
        return _jsonable(self.__dict__)


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


async def compute_control_totals(
    snapshot_id: uuid.UUID,
    db: AsyncSession,
    *,
    job_id: uuid.UUID,
    parsed_counts: dict[str, int],
) -> ControlTotals:
    p = {"sid": snapshot_id}

    stored = await count_staged_by_type(job_id, db)
    parsed_vs_stored = {
        t: (parsed_counts.get(t, 0), stored.get(t, 0)) for t in sorted(set(parsed_counts) | set(stored))
    }

    by_type = {
        r.name: r.n
        for r in (await db.execute(text(
            """SELECT vt.name, COUNT(*) AS n FROM voucher v
               JOIN voucher_type vt ON vt.id = v.voucher_type_id
               WHERE v.snapshot_id = :sid GROUP BY vt.name ORDER BY vt.name"""), p)).all()
    }

    flags = (await db.execute(text(
        """SELECT
             COUNT(*) FILTER (WHERE in_period AND NOT is_cancelled AND NOT is_optional
                              AND NOT is_post_dated)           AS normal,
             COUNT(*) FILTER (WHERE is_cancelled)              AS cancelled,
             COUNT(*) FILTER (WHERE is_optional)               AS optional,
             COUNT(*) FILTER (WHERE is_post_dated)             AS post_dated,
             COUNT(*) FILTER (WHERE NOT in_period)             AS out_of_period,
             MIN(voucher_date) AS min_date, MAX(voucher_date) AS max_date
           FROM voucher WHERE snapshot_id = :sid"""), p)).one()

    amounts = await db.execute(text(
        """SELECT vt.name, COALESCE(SUM(vl.debit),0) AS d, COALESCE(SUM(vl.credit),0) AS c
           FROM voucher_line vl
           JOIN voucher v ON v.id = vl.voucher_id
           JOIN voucher_type vt ON vt.id = v.voucher_type_id
           WHERE v.snapshot_id = :sid AND v.in_period AND NOT v.is_cancelled
           GROUP BY vt.name ORDER BY vt.name"""), p)
    debit_by_type: dict[str, Decimal] = {}
    credit_by_type: dict[str, Decimal] = {}
    for r in amounts.all():
        debit_by_type[r.name] = r.d
        credit_by_type[r.name] = r.c

    bal = (await db.execute(text(
        """SELECT COALESCE(SUM(opening_debit),0) AS od, COALESCE(SUM(opening_credit),0) AS oc,
                  COALESCE(SUM(closing_debit),0) AS cd, COALESCE(SUM(closing_credit),0) AS cc
           FROM ledger_period_balance WHERE snapshot_id = :sid AND period_key = :pk"""),
        {"sid": snapshot_id, "pk": ANNUAL_PERIOD_KEY})).one()

    used = (await db.execute(text(
        """SELECT COUNT(DISTINCT vl.ledger_id) FROM voucher_line vl
           JOIN voucher v ON v.id = vl.voucher_id WHERE v.snapshot_id = :sid"""), p)).scalar_one()

    return ControlTotals(
        record_counts=dict(parsed_counts),
        parsed_vs_stored=parsed_vs_stored,
        voucher_by_type=by_type,
        voucher_normal=flags.normal,
        voucher_cancelled=flags.cancelled,
        voucher_optional=flags.optional,
        voucher_post_dated=flags.post_dated,
        voucher_out_of_period=flags.out_of_period,
        total_debit=sum(debit_by_type.values(), Decimal("0")),
        total_credit=sum(credit_by_type.values(), Decimal("0")),
        debit_by_type=debit_by_type,
        credit_by_type=credit_by_type,
        opening_debit_total=bal.od,
        opening_credit_total=bal.oc,
        closing_debit_total=bal.cd,
        closing_credit_total=bal.cc,
        tb_debit=bal.cd,
        tb_credit=bal.cc,
        tb_net=bal.cd - bal.cc,
        min_voucher_date=flags.min_date,
        max_voucher_date=flags.max_date,
        distinct_ledgers_used=used,
        canonical_content_hash=await compute_content_hash(snapshot_id, db),
    )


# Each query returns ONE text column per row, built only from business data (never ids or
# insertion order). Sorting the strings makes the hash independent of load order, so an XML
# and a JSON export of the same books hash identically.
_HASH_QUERIES: list[tuple[str, str]] = [
    ("group", """
        SELECT concat_ws('|', g.name_key, COALESCE(p.name_key, ''), COALESCE(g.nature, ''))
        FROM ledger_group g LEFT JOIN ledger_group p ON p.id = g.parent_id
        WHERE g.snapshot_id = :sid"""),
    ("ledger", """
        SELECT concat_ws('|', l.name_key, g.name_key, l.opening_debit::text, l.opening_credit::text,
                         COALESCE(l.pan, ''), COALESCE(l.gstin, ''))
        FROM ledger l JOIN ledger_group g ON g.id = l.group_id WHERE l.snapshot_id = :sid"""),
    ("voucher", """
        SELECT concat_ws('|',
            COALESCE(v.tally_guid, ''), vt.name, COALESCE(v.voucher_number, ''),
            v.voucher_date::text, v.is_cancelled::text, v.is_optional::text,
            v.is_post_dated::text, v.in_period::text, COALESCE(pl.name_key, ''),
            COALESCE(v.narration, ''),
            COALESCE((SELECT string_agg(l.name_key || ':' || vl.debit::text || ':' || vl.credit::text,
                                        ',' ORDER BY l.name_key, vl.debit, vl.credit)
                      FROM voucher_line vl JOIN ledger l ON l.id = vl.ledger_id
                      WHERE vl.voucher_id = v.id), ''))
        FROM voucher v
        JOIN voucher_type vt ON vt.id = v.voucher_type_id
        LEFT JOIN ledger pl ON pl.id = v.party_ledger_id
        WHERE v.snapshot_id = :sid"""),
    ("stock_item", """
        SELECT concat_ws('|', name, COALESCE(unit, ''), COALESCE(opening_qty::text, ''),
                         COALESCE(opening_value::text, ''))
        FROM stock_item WHERE snapshot_id = :sid"""),
]


async def compute_content_hash(snapshot_id: uuid.UUID, db: AsyncSession) -> str:
    """SHA256 over the business content of a snapshot (ids, ordering and attrs excluded)."""
    digest = hashlib.sha256()
    for label, sql in _HASH_QUERIES:
        rows = [r[0] for r in (await db.execute(text(sql), {"sid": snapshot_id})).all()]
        rows.sort()
        digest.update(f"#{label}:{len(rows)}\n".encode())
        for row in rows:
            digest.update(row.encode("utf-8"))
            digest.update(b"\n")
    return digest.hexdigest()
