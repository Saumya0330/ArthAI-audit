"""Stage ``m4.opening_balances`` (M4 sections 7 and 8.2): prior-year closing vs current-year opening."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select

from app.audit.context import StageContext
from app.audit.registry import define_stage
from app.audit.stage_helpers import run_stage_rules
from app.config import settings
from app.db.bulk import bulk_insert
from app.m4 import prior_year, queries
from app.m4.keys import MODULE, OPENING_BALANCES, TRIAL_BALANCE
from app.m4.linking import link_ledgers
from app.m4.outputs import serialize_tables
from app.m4.py_import import PYImportError, parse_py_tb
from app.models.m4 import M4OpeningComparison, M4PyBalance
from app.models.source import SourceFile
from app.storage.local import LocalFileStore

ZERO = Decimal("0")


@dataclass
class PyBal:
    name: str
    key: str
    group_name: str | None
    group_path: str | None
    nature: str | None
    net: Decimal


async def _load_prior_engagement(ctx: StageContext) -> tuple[list[PyBal], str | None]:
    from app.models.tenancy import Engagement

    engagement = await ctx.db.get(Engagement, ctx.engagement.engagement_id)
    found = await prior_year.find_prior_engagement(ctx.db, engagement)
    if found is None:
        return [], None
    _eng, snap = found
    rows = await queries.ledger_tb(ctx.db, snap.id)
    groups = await queries.group_infos(ctx.db, snap.id)
    out = []
    for r in rows:
        g = groups.get(r.group_id)
        out.append(PyBal(r.name, r.key, r.group_name, g.path if g else None, r.nature, r.closing_net))
    return out, str(snap.id)


async def _load_uploaded(ctx: StageContext) -> tuple[list[PyBal], str]:
    file_id = ctx.inputs.get("prior_year.tb_file")
    if not file_id:
        raise PYImportError("prior_year.tb_file is required when the prior-year source is uploaded_tb")
    sf = (await ctx.db.execute(select(SourceFile).where(SourceFile.id == uuid.UUID(str(file_id))))).scalar_one()
    path = LocalFileStore(settings.file_storage_base).resolve(sf.storage_uri)
    parsed = parse_py_tb(path.read_bytes(), sf.filename)
    from app.ingestion.normalizers import normalize_name_key

    return [PyBal(p.ledger_name, normalize_name_key(p.ledger_name), p.group_name, p.group_name, None, p.net) for p in parsed], str(sf.id)


async def opening_balances_runner(ctx: StageContext) -> None:
    run_id, firm_id = ctx.audit_run_id, ctx.engagement.firm_id
    source = ctx.inputs.get("prior_year.source") or "none"
    tolerance: Decimal = ctx.inputs.get("m4.opening_tolerance", ZERO)

    py: list[PyBal] = []
    source_ref: str | None = None
    if source == "prior_engagement":
        py, source_ref = await _load_prior_engagement(ctx)
    elif source == "uploaded_tb":
        py, source_ref = await _load_uploaded(ctx)

    await bulk_insert(ctx.write_db, M4PyBalance, [{
        "id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "py_ledger_name": p.name, "py_ledger_key": p.key,
        "py_group_name": p.group_name, "py_group_path": p.group_path, "py_nature": p.nature,
        "closing_debit": max(p.net, ZERO), "closing_credit": max(-p.net, ZERO), "source": source, "source_ref": source_ref}
        for p in py])

    comparison: list[dict] = []
    if py:
        cy = await queries.ledger_tb(ctx.db, ctx.snapshot_id)
        manual = [(r["py_ledger_name"], r["cy_ledger_name"]) for r in (ctx.inputs.get("prior_year.ledger_links") or [])]
        links = link_ledgers([p.key for p in py], [c.key for c in cy], manual)
        py_by_key = {p.key: p for p in py}
        linked: dict[str, list[tuple[PyBal, str]]] = {}
        for py_key, (cy_key, method) in links.items():
            if cy_key is not None:
                linked.setdefault(cy_key, []).append((py_by_key[py_key], method))

        def row(**kw):
            base = {"id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "cy_ledger_id": None, "cy_ledger_key": None,
                    "py_ledger_key": None, "link_method": "none", "cy_opening_net": None, "py_closing_net": None,
                    "difference_net": None, "nature": None}
            base.update(kw)
            return base

        for c in cy:
            pairs = linked.get(c.key, [])
            py_net = sum((p.net for p, _m in pairs), ZERO) if pairs else None
            py_keys = "; ".join(sorted(p.key for p, _m in pairs)) if pairs else None
            methods = {m for _p, m in pairs}
            method = "manual" if "manual" in methods else (sorted(methods)[0] if methods else "none")
            common = dict(cy_ledger_id=c.ledger_id, cy_ledger_key=c.key, py_ledger_key=py_keys, link_method=method,
                          cy_opening_net=c.opening_net, py_closing_net=py_net, nature=c.nature)
            if c.nature in ("asset", "liability"):
                if pairs:
                    diff = c.opening_net - py_net
                    comparison.append(row(**common, difference_net=diff, status="matched" if abs(diff) <= tolerance else "differs"))
                elif c.opening_net != 0:
                    comparison.append(row(**common, status="cy_only"))
            elif c.nature in ("income", "expense") and c.opening_net != 0:
                comparison.append(row(**common, difference_net=(c.opening_net - py_net) if pairs else None, status="pl_ledger_with_opening"))
        for p in py:
            if links[p.key][0] is None and p.net != 0 and p.nature not in ("income", "expense"):
                comparison.append(row(py_ledger_key=p.key, py_closing_net=p.net, nature=p.nature, status="py_only"))
    await bulk_insert(ctx.write_db, M4OpeningComparison, comparison)

    await ctx.write_db.commit()
    await run_stage_rules(ctx)


async def serialize_ob(db, run_id):
    return await serialize_tables(db, run_id, [
        (M4PyBalance, ["py_ledger_key"]), (M4OpeningComparison, ["status", "cy_ledger_key", "py_ledger_key"])])


define_stage(
    key=OPENING_BALANCES, module=MODULE, title="Opening balances vs prior-year closing",
    description="Compares this year's opening balances with last year's closing balances (SA 510), from the previous "
                "engagement or an uploaded trial balance, linking renamed ledgers only by exact, unique-normalised or manual links.",
    depends_on=[TRIAL_BALANCE], requires={"inputs": ["prior_year.source"]}, runner=opening_balances_runner,
    serialize_outputs=serialize_ob, output_tables=("m4_py_balance", "m4_opening_comparison"),
)
