"""DQ001–DQ017 implementations (plan §7.2).

Checks DQ001/DQ004/DQ005/DQ013 (and the loader-detected part of DQ015) are *raised while the
data is resolved/normalised* — they are emitted here by draining the ``IssueCollector`` so every
issue still flows through a registered check and the single gate.
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.ingestion.aggregate_builder import ANNUAL_PERIOD_KEY
from app.ingestion.context import PipelineContext, make_issue
from app.ingestion.normalizers import convert_tally_amount, parse_tally_date
from app.models.source import DataSnapshot
from app.models.staging import IngestionIssue, SourceRecord
from app.models.tenancy import Engagement
from app.quality.codes import DESCRIPTIONS, DEFAULT_SEVERITY, DQCode, Severity
from app.quality.engine import DQCheck, register_check

PER_CHECK_LIMIT = 500  # max individual issues one check emits; the rest become a summary


def _cap(job_id: uuid.UUID, code: DQCode, issues: list[IngestionIssue]) -> list[IngestionIssue]:
    if len(issues) <= PER_CHECK_LIMIT:
        return issues
    extra = len(issues) - PER_CHECK_LIMIT
    kept = issues[:PER_CHECK_LIMIT]
    kept.append(
        make_issue(
            job_id, code,
            f"{extra} further {code.value} findings not listed individually (limit {PER_CHECK_LIMIT}).",
            severity=issues[0].severity, context={"suppressed": extra},
        )
    )
    return kept


async def _engagement(db: AsyncSession, snapshot_id: uuid.UUID) -> Engagement:
    return (
        await db.execute(
            select(Engagement)
            .join(DataSnapshot, DataSnapshot.engagement_id == Engagement.id)
            .where(DataSnapshot.id == snapshot_id)
        )
    ).scalar_one()


def _drain(ctx: PipelineContext | None, code: DQCode) -> list[IngestionIssue]:
    return ctx.collector.pop(code) if ctx and ctx.collector else []


class _BaseCheck(DQCheck):
    code: str
    description: str
    severity: str

    def issue(self, job_id: uuid.UUID, message: str, **kw: Any) -> IngestionIssue:
        return make_issue(job_id, DQCode(self.code), message, **kw)


def _meta(code: DQCode) -> dict[str, str]:
    return {"code": code.value, "description": DESCRIPTIONS[code], "severity": DEFAULT_SEVERITY[code].value}


# ----------------------------------------------------------------------------------------
@register_check
class DQ001FileParses(_BaseCheck):
    code, description, severity = (_meta(DQCode.DQ001)[k] for k in ("code", "description", "severity"))

    async def run(self, job_id, snapshot_id, db, ctx=None):
        return _drain(ctx, DQCode.DQ001)


# ----------------------------------------------------------------------------------------
@register_check
class DQ002CompanyPeriod(_BaseCheck):
    code, description, severity = (_meta(DQCode.DQ002)[k] for k in ("code", "description", "severity"))

    async def run(self, job_id, snapshot_id, db, ctx=None):
        eng = await _engagement(db, snapshot_id)
        companies = (
            await db.execute(
                select(SourceRecord).where(SourceRecord.job_id == job_id, SourceRecord.record_type == "company")
            )
        ).scalars().all()

        if not companies:
            return [self.issue(
                job_id,
                "The export contains no COMPANY record, so the company period could not be checked "
                "against the engagement financial year.",
                severity=Severity.WARNING,
                context={"fy_start": eng.fy_start.isoformat(), "fy_end": eng.fy_end.isoformat()},
            )]

        issues: list[IngestionIssue] = []
        for sr in companies:
            p = sr.payload
            start = parse_tally_date(p.get("STARTINGFROM") or p.get("FROMDATE"))
            end = parse_tally_date(p.get("ENDINGAT") or p.get("TODATE"))
            if start is None or end is None:
                issues.append(self.issue(
                    job_id, "Company period dates are missing or unparseable; period could not be verified.",
                    severity=Severity.WARNING, source_record_id=sr.id,
                    context={"raw_start": str(p.get("STARTINGFROM") or p.get("FROMDATE")),
                             "raw_end": str(p.get("ENDINGAT") or p.get("TODATE"))},
                ))
            elif start > eng.fy_start or end < eng.fy_end:
                issues.append(self.issue(
                    job_id,
                    f"Company period {start}..{end} does not cover engagement FY {eng.fy_start}..{eng.fy_end}.",
                    source_record_id=sr.id,
                    context={"company_start": start.isoformat(), "company_end": end.isoformat(),
                             "fy_start": eng.fy_start.isoformat(), "fy_end": eng.fy_end.isoformat()},
                ))
        return issues


# ----------------------------------------------------------------------------------------
@register_check
class DQ003VoucherBalances(_BaseCheck):
    code, description, severity = (_meta(DQCode.DQ003)[k] for k in ("code", "description", "severity"))

    async def run(self, job_id, snapshot_id, db, ctx=None):
        rows = (
            await db.execute(
                text(
                    """
                    SELECT v.id, v.voucher_number, v.voucher_date, v.source_record_id,
                           ABS(SUM(vl.debit) - SUM(vl.credit)) AS diff,
                           SUM(vl.debit) AS debit, SUM(vl.credit) AS credit
                    FROM voucher v
                    JOIN voucher_line vl ON vl.voucher_id = v.id
                    WHERE v.snapshot_id = :sid
                      AND COALESCE(v.attrs ->> 'has_unresolved_lines', 'false') <> 'true'
                    GROUP BY v.id
                    HAVING ABS(SUM(vl.debit) - SUM(vl.credit)) > :tol
                    ORDER BY v.voucher_date, v.voucher_number
                    """
                ),
                {"sid": snapshot_id, "tol": settings.balance_tolerance},
            )
        ).all()
        issues = [
            self.issue(
                job_id,
                f"Voucher '{r.voucher_number or r.id}' dated {r.voucher_date} does not balance "
                f"(debit {r.debit} vs credit {r.credit}).",
                source_record_id=r.source_record_id,
                context={"voucher_id": str(r.id), "debit": str(r.debit), "credit": str(r.credit),
                         "difference": str(r.diff)},
            )
            for r in rows
        ]
        return _cap(job_id, DQCode.DQ003, issues)


# ----------------------------------------------------------------------------------------
@register_check
class DQ004LineReferences(_BaseCheck):
    code, description, severity = (_meta(DQCode.DQ004)[k] for k in ("code", "description", "severity"))

    async def run(self, job_id, snapshot_id, db, ctx=None):
        return _drain(ctx, DQCode.DQ004)


@register_check
class DQ005GroupReferences(_BaseCheck):
    code, description, severity = (_meta(DQCode.DQ005)[k] for k in ("code", "description", "severity"))

    async def run(self, job_id, snapshot_id, db, ctx=None):
        # Unresolved parents and cycles are detected while loading (a cycle cannot even be
        # inserted). This SQL is the belt-and-braces check on what actually got stored.
        rows = (
            await db.execute(
                text(
                    """
                    WITH RECURSIVE walk AS (
                        SELECT id, parent_id, ARRAY[id] AS path, false AS cyclic
                        FROM ledger_group WHERE snapshot_id = :sid
                      UNION ALL
                        SELECT w.id, g.parent_id, w.path || g.id, g.id = ANY(w.path)
                        FROM walk w JOIN ledger_group g ON g.id = w.parent_id
                        WHERE NOT w.cyclic
                    )
                    SELECT DISTINCT w.id, g.name FROM walk w JOIN ledger_group g ON g.id = w.id
                    WHERE w.cyclic
                    """
                ),
                {"sid": snapshot_id},
            )
        ).all()
        issues = _drain(ctx, DQCode.DQ005)
        issues += [
            self.issue(job_id, f"Group '{r.name}' is part of a parent-group cycle.",
                       context={"group_id": str(r.id)})
            for r in rows
        ]
        return issues


# ----------------------------------------------------------------------------------------
@register_check
class DQ006DuplicateKeys(_BaseCheck):
    code, description, severity = (_meta(DQCode.DQ006)[k] for k in ("code", "description", "severity"))

    async def run(self, job_id, snapshot_id, db, ctx=None):
        # source_record is UNIQUE(job_id, record_type, source_key), so duplicates can only be
        # seen while streaming the file; the pipeline records them in ctx.duplicate_keys.
        if ctx is None:
            return []
        issues = [
            self.issue(
                job_id,
                f"Duplicate {rtype} key '{key}' in the file; only the first occurrence was kept.",
                context={"record_type": rtype, "source_key": key},
            )
            for rtype, keys in ctx.duplicate_keys.items()
            for key in keys
        ]
        return _cap(job_id, DQCode.DQ006, issues)


# ----------------------------------------------------------------------------------------
@register_check
class DQ007OutOfPeriod(_BaseCheck):
    code, description, severity = (_meta(DQCode.DQ007)[k] for k in ("code", "description", "severity"))

    async def run(self, job_id, snapshot_id, db, ctx=None):
        r = (
            await db.execute(
                text(
                    """SELECT COUNT(*) AS n, MIN(voucher_date) AS first, MAX(voucher_date) AS last
                       FROM voucher WHERE snapshot_id = :sid AND in_period = false"""
                ),
                {"sid": snapshot_id},
            )
        ).one()
        if not r.n:
            return []
        return [self.issue(
            job_id,
            f"{r.n} voucher(s) fall outside the engagement period "
            f"({r.first}..{r.last}); they are stored but excluded from period totals.",
            context={"count": r.n, "earliest": str(r.first), "latest": str(r.last)},
        )]


@register_check
class DQ008DuplicateVoucherNumbers(_BaseCheck):
    code, description, severity = (_meta(DQCode.DQ008)[k] for k in ("code", "description", "severity"))

    async def run(self, job_id, snapshot_id, db, ctx=None):
        rows = (
            await db.execute(
                text(
                    """SELECT vt.name AS type_name, v.voucher_number, COUNT(*) AS n
                       FROM voucher v JOIN voucher_type vt ON vt.id = v.voucher_type_id
                       WHERE v.snapshot_id = :sid AND v.in_period = true AND v.voucher_number IS NOT NULL
                       GROUP BY vt.name, v.voucher_number HAVING COUNT(*) > 1
                       ORDER BY vt.name, v.voucher_number"""
                ),
                {"sid": snapshot_id},
            )
        ).all()
        issues = [
            self.issue(
                job_id,
                f"Voucher number '{r.voucher_number}' is used {r.n} times for type '{r.type_name}'.",
                context={"voucher_type": r.type_name, "voucher_number": r.voucher_number, "count": r.n},
            )
            for r in rows
        ]
        return _cap(job_id, DQCode.DQ008, issues)


@register_check
class DQ009SoftStateCounts(_BaseCheck):
    code, description, severity = (_meta(DQCode.DQ009)[k] for k in ("code", "description", "severity"))

    async def run(self, job_id, snapshot_id, db, ctx=None):
        r = (
            await db.execute(
                text(
                    """SELECT COUNT(*) FILTER (WHERE is_cancelled)  AS cancelled,
                              COUNT(*) FILTER (WHERE is_optional)   AS optional,
                              COUNT(*) FILTER (WHERE is_post_dated) AS post_dated
                       FROM voucher WHERE snapshot_id = :sid"""
                ),
                {"sid": snapshot_id},
            )
        ).one()
        if not (r.cancelled or r.optional or r.post_dated):
            return []
        return [self.issue(
            job_id,
            f"Soft-state vouchers stored with flags: {r.cancelled} cancelled, "
            f"{r.optional} optional, {r.post_dated} post-dated.",
            context={"cancelled": r.cancelled, "optional": r.optional, "post_dated": r.post_dated},
        )]


# ----------------------------------------------------------------------------------------
@register_check
class DQ010OpeningMovementClosing(_BaseCheck):
    code, description, severity = (_meta(DQCode.DQ010)[k] for k in ("code", "description", "severity"))

    async def run(self, job_id, snapshot_id, db, ctx=None):
        rows = (
            await db.execute(
                text(
                    """SELECT l.id, l.name, l.source_record_id, g.nature,
                              sr.payload ->> 'CLOSINGBALANCE' AS raw_closing,
                              sr.payload ->> 'ISDEEMEDPOSITIVE' AS raw_deemed,
                              b.closing_debit, b.closing_credit
                       FROM ledger l
                       JOIN ledger_group g ON g.id = l.group_id
                       JOIN source_record sr ON sr.id = l.source_record_id
                       JOIN ledger_period_balance b
                         ON b.ledger_id = l.id AND b.snapshot_id = l.snapshot_id AND b.period_key = :pk
                       WHERE l.snapshot_id = :sid
                         AND COALESCE(sr.payload ->> 'CLOSINGBALANCE', '') <> ''"""
                ),
                {"sid": snapshot_id, "pk": ANNUAL_PERIOD_KEY},
            )
        ).all()  # empty when the export carries no closing balances → check is skipped

        issues: list[IngestionIssue] = []
        for r in rows:
            exp_d, exp_c = convert_tally_amount(r.raw_closing, r.raw_deemed)
            diff = abs((exp_d - exp_c) - (r.closing_debit - r.closing_credit))
            if diff > settings.balance_tolerance:
                issues.append(self.issue(
                    job_id,
                    f"Ledger '{r.name}': computed closing balance differs from the export's "
                    f"closing balance by {diff}.",
                    source_record_id=r.source_record_id,
                    context={"ledger_id": str(r.id), "exported_net_debit": str(exp_d - exp_c),
                             "computed_net_debit": str(r.closing_debit - r.closing_credit)},
                ))
        return _cap(job_id, DQCode.DQ010, issues)


@register_check
class DQ011TrialBalance(_BaseCheck):
    code, description, severity = (_meta(DQCode.DQ011)[k] for k in ("code", "description", "severity"))

    async def run(self, job_id, snapshot_id, db, ctx=None):
        r = (
            await db.execute(
                text(
                    """SELECT COALESCE(SUM(closing_debit), 0) AS d, COALESCE(SUM(closing_credit), 0) AS c
                       FROM ledger_period_balance WHERE snapshot_id = :sid AND period_key = :pk"""
                ),
                {"sid": snapshot_id, "pk": ANNUAL_PERIOD_KEY},
            )
        ).one()
        net: Decimal = r.d - r.c
        if abs(net) <= settings.balance_tolerance:
            return []
        return [self.issue(
            job_id,
            f"Trial balance does not net to zero: debit {r.d} vs credit {r.c} (difference {net}).",
            context={"closing_debit": str(r.d), "closing_credit": str(r.c), "net": str(net)},
        )]


@register_check
class DQ012UnusualSign(_BaseCheck):
    code, description, severity = (_meta(DQCode.DQ012)[k] for k in ("code", "description", "severity"))

    async def run(self, job_id, snapshot_id, db, ctx=None):
        rows = (
            await db.execute(
                text(
                    """SELECT l.id, l.name, l.source_record_id, g.name_key AS group_key, g.nature,
                              b.closing_debit, b.closing_credit
                       FROM ledger l
                       JOIN ledger_group g ON g.id = l.group_id
                       JOIN ledger_period_balance b
                         ON b.ledger_id = l.id AND b.snapshot_id = l.snapshot_id AND b.period_key = :pk
                       WHERE l.snapshot_id = :sid
                         AND (
                              (g.name_key IN ('cash-in-hand', 'bank accounts') AND b.closing_credit > 0)
                           OR (g.nature = 'expense' AND b.closing_credit > 0)
                           OR (g.nature = 'income'  AND b.closing_debit  > 0)
                         )
                       ORDER BY l.name"""
                ),
                {"sid": snapshot_id, "pk": ANNUAL_PERIOD_KEY},
            )
        ).all()
        issues = []
        for r in rows:
            side = "credit" if r.closing_credit > 0 else "debit"
            amount = r.closing_credit if side == "credit" else r.closing_debit
            kind = "cash/bank" if r.group_key in ("cash-in-hand", "bank accounts") else r.nature
            issues.append(self.issue(
                job_id,
                f"Ledger '{r.name}' ({kind}) has an unusual {side} closing balance of {amount}.",
                source_record_id=r.source_record_id,
                context={"ledger_id": str(r.id), "nature": r.nature, "closing_side": side,
                         "amount": str(amount)},
            ))
        return _cap(job_id, DQCode.DQ012, issues)


@register_check
class DQ013UnparseableValues(_BaseCheck):
    code, description, severity = (_meta(DQCode.DQ013)[k] for k in ("code", "description", "severity"))

    async def run(self, job_id, snapshot_id, db, ctx=None):
        return _drain(ctx, DQCode.DQ013)


@register_check
class DQ014PartyIdentifiers(_BaseCheck):
    code, description, severity = (_meta(DQCode.DQ014)[k] for k in ("code", "description", "severity"))

    async def run(self, job_id, snapshot_id, db, ctx=None):
        rows = (
            await db.execute(
                text(
                    """SELECT l.id, l.name, l.source_record_id, lg.name AS group_name
                       FROM ledger l JOIN ledger_group lg ON lg.id = l.group_id
                       WHERE l.snapshot_id = :sid
                         AND lg.name_key IN ('sundry debtors', 'sundry creditors')
                         AND l.pan IS NULL AND l.gstin IS NULL
                       ORDER BY l.name"""
                ),
                {"sid": snapshot_id},
            )
        ).all()
        issues = [
            self.issue(
                job_id, f"Party ledger '{r.name}' ({r.group_name}) has neither PAN nor GSTIN.",
                source_record_id=r.source_record_id, context={"ledger_id": str(r.id)},
            )
            for r in rows
        ]
        return _cap(job_id, DQCode.DQ014, issues)


@register_check
class DQ015NearDuplicateNames(_BaseCheck):
    code, description, severity = (_meta(DQCode.DQ015)[k] for k in ("code", "description", "severity"))

    async def run(self, job_id, snapshot_id, db, ctx=None):
        rows = (
            await db.execute(
                text(
                    """SELECT name_key, array_agg(DISTINCT name) AS names
                       FROM ledger WHERE snapshot_id = :sid
                       GROUP BY name_key HAVING COUNT(DISTINCT name) > 1
                       ORDER BY name_key"""
                ),
                {"sid": snapshot_id},
            )
        ).all()
        issues = _drain(ctx, DQCode.DQ015)
        issues += [
            self.issue(
                job_id,
                f"Ledger names differ only by case/whitespace: {', '.join(repr(n) for n in r.names)}.",
                context={"name_key": r.name_key, "names": list(r.names)},
            )
            for r in rows
        ]
        return _cap(job_id, DQCode.DQ015, issues)


@register_check
class DQ016ParsedEqualsStored(_BaseCheck):
    code, description, severity = (_meta(DQCode.DQ016)[k] for k in ("code", "description", "severity"))

    async def run(self, job_id, snapshot_id, db, ctx=None):
        if ctx is None:
            return []
        stored = {
            r.record_type: r.n
            for r in (
                await db.execute(
                    text("SELECT record_type, COUNT(*) AS n FROM source_record WHERE job_id = :jid GROUP BY record_type"),
                    {"jid": job_id},
                )
            ).all()
        }
        issues = []
        for rtype in sorted(set(ctx.record_counts) | set(stored)):
            # Duplicates are parsed but (by design) stored once; DQ006 already reports them.
            expected = ctx.record_counts.get(rtype, 0) - len(ctx.duplicate_keys.get(rtype, []))
            actual = stored.get(rtype, 0)
            if expected != actual:
                issues.append(self.issue(
                    job_id,
                    f"Parsed {expected} '{rtype}' record(s) but {actual} are stored.",
                    context={"record_type": rtype, "parsed": expected, "stored": actual},
                ))
        return issues


# ----------------------------------------------------------------------------------------
# M2 extension point: DQ017 - Tally company identity vs the client profile
# ----------------------------------------------------------------------------------------
def _company_gstins(payload: dict) -> list[str]:
    """GSTINs a Tally COMPANY record may carry. Field names are [VERIFY]-pending against a real
    TallyPrime export (M2 open question Q5), so every read is defensive (as_list, strings only)."""
    from app.ingestion.normalizers import as_list
    from app.onboarding.validators import normalize_id

    found: list[str] = []
    for value in as_list(payload.get("GSTREGISTRATIONNUMBER")):
        if isinstance(value, str) and value.strip():
            found.append(normalize_id(value))
    for entry in as_list(payload.get("GSTREGISTRATIONS.LIST")):  # [VERIFY] sub-list name
        if isinstance(entry, dict):
            value = entry.get("GSTREGISTRATIONNUMBER")
            if isinstance(value, str) and value.strip():
                found.append(normalize_id(value))
    return found


@register_check
class DQ017CompanyIdentity(_BaseCheck):
    code, description, severity = (_meta(DQCode.DQ017)[k] for k in ("code", "description", "severity"))

    async def run(self, job_id, snapshot_id, db, ctx=None):
        from app.models.onboarding import ClientGstRegistration
        from app.models.tenancy import Client
        from app.onboarding.validators import mask_id, normalize_id, validate_pan_format

        client = (
            await db.execute(
                select(Client).join(Engagement, Engagement.client_id == Client.id)
                .join(DataSnapshot, DataSnapshot.engagement_id == Engagement.id)
                .where(DataSnapshot.id == snapshot_id)
            )
        ).scalar_one()
        # Legacy / unvalidated clients have nothing trustworthy to compare against.
        if client.onboarding_status == "legacy" or not client.pan or not validate_pan_format(client.pan).valid:
            return []

        registered = {
            g for (g,) in (
                await db.execute(select(ClientGstRegistration.gstin).where(ClientGstRegistration.client_id == client.id))
            ).all()
        }
        companies = (
            await db.execute(
                select(SourceRecord).where(SourceRecord.job_id == job_id, SourceRecord.record_type == "company")
            )
        ).scalars().all()

        issues: list[IngestionIssue] = []
        for sr in companies:
            tally_pan = sr.payload.get("INCOMETAXNUMBER")
            if isinstance(tally_pan, str) and tally_pan.strip():
                tally_pan = normalize_id(tally_pan)
                if tally_pan != client.pan:
                    issues.append(self.issue(
                        job_id, "The PAN in the Tally company record does not match the client's PAN.",
                        source_record_id=sr.id,
                        context={"field": "INCOMETAXNUMBER", "tally": mask_id(tally_pan), "client": mask_id(client.pan)},
                    ))
            for gstin in _company_gstins(sr.payload):
                if gstin not in registered:
                    issues.append(self.issue(
                        job_id, "A GSTIN in the Tally company record is not among the client's GST registrations.",
                        source_record_id=sr.id,
                        context={"field": "GSTREGISTRATIONNUMBER", "tally": mask_id(gstin)},
                    ))
        return issues
