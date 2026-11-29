"""M4 explorer (drill-down) endpoints: engagement-scoped, read-only, not run-pinned."""
import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id
from app.m4 import explorer as ex

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]
Snapshot = Annotated[uuid.UUID | None, Query(description="Defaults to the engagement's active snapshot")]
IncludeOptional = Annotated[bool, Query(description="Include optional vouchers (comparison only)")]
IncludeCancelled = Annotated[bool, Query(description="Include cancelled vouchers (comparison only)")]
Limit = Annotated[int | None, Query(ge=1, le=ex.MAX_LIMIT)]
DateFrom = Annotated[date | None, Query(alias="from")]
DateTo = Annotated[date | None, Query(alias="to")]

router = APIRouter()


async def _snap(db, firm_id, engagement_id, snapshot_id) -> uuid.UUID:
    return (await ex.resolve(db, firm_id, engagement_id, snapshot_id))[1].id


def _csv(data: bytes, name: str) -> Response:
    return Response(data, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/{engagement_id}/explorer/groups")
async def groups(engagement_id: uuid.UUID, db: Db, firm_id: Firm, snapshot_id: Snapshot = None,
                 include_optional: IncludeOptional = False, include_cancelled: IncludeCancelled = False) -> dict[str, Any]:
    sid = await _snap(db, firm_id, engagement_id, snapshot_id)
    return await ex.group_tree(db, sid, include_optional=include_optional, include_cancelled=include_cancelled)


@router.get("/{engagement_id}/explorer/ledgers")
async def ledgers(engagement_id: uuid.UUID, db: Db, firm_id: Firm, search: str | None = None, group_id: uuid.UUID | None = None,
                  nature: str | None = None, nonzero: bool = False, limit: Limit = None, offset: Annotated[int, Query(ge=0)] = 0,
                  snapshot_id: Snapshot = None, include_optional: IncludeOptional = False,
                  include_cancelled: IncludeCancelled = False) -> dict[str, Any]:
    sid = await _snap(db, firm_id, engagement_id, snapshot_id)
    return await ex.ledger_page(db, sid, search=search, group_id=group_id, nature=nature, nonzero=nonzero, limit=ex.clamp_limit(limit),
                                offset=offset, include_optional=include_optional, include_cancelled=include_cancelled)


@router.get("/{engagement_id}/explorer/ledgers/{ledger_id}")
async def ledger_detail(engagement_id: uuid.UUID, ledger_id: uuid.UUID, db: Db, firm_id: Firm, snapshot_id: Snapshot = None,
                        include_optional: IncludeOptional = False, include_cancelled: IncludeCancelled = False) -> dict[str, Any]:
    sid = await _snap(db, firm_id, engagement_id, snapshot_id)
    return await ex.ledger_detail(db, sid, ledger_id, include_optional=include_optional, include_cancelled=include_cancelled)


@router.get("/{engagement_id}/explorer/ledgers/{ledger_id}/statement")
async def statement(engagement_id: uuid.UUID, ledger_id: uuid.UUID, db: Db, firm_id: Firm, date_from: DateFrom = None,
                    date_to: DateTo = None, cursor: str | None = None, limit: Limit = None, snapshot_id: Snapshot = None,
                    include_optional: IncludeOptional = False, include_cancelled: IncludeCancelled = False) -> dict[str, Any]:
    sid = await _snap(db, firm_id, engagement_id, snapshot_id)
    return await ex.statement(db, sid, ledger_id, date_from=date_from, date_to=date_to, cursor=cursor, limit=ex.clamp_limit(limit),
                              include_optional=include_optional, include_cancelled=include_cancelled)


@router.get("/{engagement_id}/explorer/ledgers/{ledger_id}/statement.csv")
async def statement_csv(engagement_id: uuid.UUID, ledger_id: uuid.UUID, db: Db, firm_id: Firm, date_from: DateFrom = None,
                        date_to: DateTo = None, snapshot_id: Snapshot = None, include_optional: IncludeOptional = False,
                        include_cancelled: IncludeCancelled = False) -> Response:
    sid = await _snap(db, firm_id, engagement_id, snapshot_id)
    data = await ex.statement_csv(db, sid, ledger_id, date_from=date_from, date_to=date_to,
                                  include_optional=include_optional, include_cancelled=include_cancelled)
    return _csv(data, "ledger-statement.csv")


def _register_filters(vtype, date_from, date_to, ledger_id, min_amount, max_amount, narration, flags, include_optional, include_cancelled):
    return dict(vtype=vtype, date_from=date_from, date_to=date_to, ledger_id=ledger_id, min_amount=min_amount, max_amount=max_amount,
                narration=narration, flags=flags, include_optional=include_optional, include_cancelled=include_cancelled)


@router.get("/{engagement_id}/explorer/vouchers")
async def vouchers(engagement_id: uuid.UUID, db: Db, firm_id: Firm, type: str | None = None, date_from: DateFrom = None,
                   date_to: DateTo = None, ledger_id: uuid.UUID | None = None, min_amount: Decimal | None = None,
                   max_amount: Decimal | None = None, narration: str | None = None, flags: str | None = None,
                   cursor: str | None = None, limit: Limit = None, snapshot_id: Snapshot = None,
                   include_optional: IncludeOptional = False, include_cancelled: IncludeCancelled = False) -> dict[str, Any]:
    sid = await _snap(db, firm_id, engagement_id, snapshot_id)
    return await ex.voucher_register(db, sid, cursor=cursor, limit=ex.clamp_limit(limit), **_register_filters(
        type, date_from, date_to, ledger_id, min_amount, max_amount, narration, flags, include_optional, include_cancelled))


@router.get("/{engagement_id}/explorer/vouchers.csv")
async def vouchers_csv(engagement_id: uuid.UUID, db: Db, firm_id: Firm, type: str | None = None, date_from: DateFrom = None,
                       date_to: DateTo = None, ledger_id: uuid.UUID | None = None, min_amount: Decimal | None = None,
                       max_amount: Decimal | None = None, narration: str | None = None, flags: str | None = None,
                       snapshot_id: Snapshot = None, include_optional: IncludeOptional = False,
                       include_cancelled: IncludeCancelled = False) -> Response:
    sid = await _snap(db, firm_id, engagement_id, snapshot_id)
    data = await ex.voucher_register_csv(db, sid, **_register_filters(
        type, date_from, date_to, ledger_id, min_amount, max_amount, narration, flags, include_optional, include_cancelled))
    return _csv(data, "vouchers.csv")


@router.get("/{engagement_id}/explorer/vouchers/{voucher_id}")
async def voucher_detail(engagement_id: uuid.UUID, voucher_id: uuid.UUID, db: Db, firm_id: Firm,
                         snapshot_id: Snapshot = None) -> dict[str, Any]:
    return await ex.voucher_detail(db, await _snap(db, firm_id, engagement_id, snapshot_id), voucher_id)


@router.get("/{engagement_id}/explorer/source-records/{source_record_id}")
async def source_record(engagement_id: uuid.UUID, source_record_id: uuid.UUID, db: Db, firm_id: Firm,
                        snapshot_id: Snapshot = None) -> dict[str, Any]:
    return await ex.source_record(db, await _snap(db, firm_id, engagement_id, snapshot_id), source_record_id)


@router.get("/{engagement_id}/explorer/stock-items")
async def stock_items(engagement_id: uuid.UUID, db: Db, firm_id: Firm, search: str | None = None,
                      snapshot_id: Snapshot = None) -> dict[str, Any]:
    return await ex.stock_items(db, await _snap(db, firm_id, engagement_id, snapshot_id), search)
