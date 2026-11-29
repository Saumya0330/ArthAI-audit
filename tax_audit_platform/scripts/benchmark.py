"""Performance benchmark: synthetic Tally export -> full pipeline.

    python scripts/benchmark.py --vouchers 10000
    python scripts/benchmark.py --vouchers 100000 --keep

Records: file size, parse-only time + peak Python heap (tracemalloc), end-to-end pipeline time
with per-stage timings, and resulting table sizes. Uses the database from AUDIT_DATABASE_URL
(run ``alembic upgrade head`` first). Creates its own firm "Benchmark" - pass ``--cleanup`` to
delete the generated snapshot afterwards.
"""
import argparse
import asyncio
import hashlib
import random
import sys
import tempfile
import time
import tracemalloc
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rich.console import Console  # noqa: E402
from rich.table import Table  # noqa: E402
from sqlalchemy import text  # noqa: E402

import app.ingestion.pipeline as pipeline  # noqa: E402
from app.db.engine import async_session_factory, engine  # noqa: E402
from app.ingestion.adapters import PARSER_VERSION, detect_adapter  # noqa: E402
from app.ingestion.cleanup import purge_snapshot  # noqa: E402
from app.models.source import IngestionJob, SourceFile  # noqa: E402
from app.models.tenancy import Client, Engagement, Firm  # noqa: E402
from app.storage.local import LocalFileStore  # noqa: E402

console = Console()
N_LEDGERS = 300


def write_synthetic_export(path: Path, n_vouchers: int, seed: int = 7) -> None:
    """Stream a balanced, in-period Tally XML export to ``path`` (constant memory)."""
    rnd = random.Random(seed)
    ledgers = [f"Customer {i:04d}" for i in range(N_LEDGERS)]
    with open(path, "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="utf-8"?>\n<ENVELOPE><BODY><DATA>\n')
        f.write("<TALLYMESSAGE><COMPANY NAME='Bench Co'><STARTINGFROM>20240401</STARTINGFROM>"
                "<ENDINGAT>20250331</ENDINGAT></COMPANY></TALLYMESSAGE>\n")
        for name in ledgers + ["Sales", "HDFC Bank"]:
            parent = "Sundry Debtors" if name.startswith("Customer") else (
                "Sales Accounts" if name == "Sales" else "Bank Accounts")
            f.write(f"<TALLYMESSAGE><LEDGER NAME='{name}'><GUID>led-{name}</GUID><PARENT>{parent}</PARENT>"
                    "<OPENINGBALANCE>0</OPENINGBALANCE><ISDEEMEDPOSITIVE>Yes</ISDEEMEDPOSITIVE>"
                    "<PARTYGSTIN>27AAAPA1234A1Z5</PARTYGSTIN></LEDGER></TALLYMESSAGE>\n")
        for i in range(n_vouchers):
            amount = Decimal(rnd.randint(100, 500_000)) / 100
            day = date(2024, 4, 1).toordinal() + rnd.randint(0, 364)
            d = date.fromordinal(day).strftime("%Y%m%d")
            cust = rnd.choice(ledgers)
            receipt = i % 5 == 0
            vtype, a, b = ("Receipt", "HDFC Bank", cust) if receipt else ("Sales", cust, "Sales")
            f.write(
                f"<TALLYMESSAGE><VOUCHER><GUID>v-{i}</GUID><ALTERID>{i}</ALTERID>"
                f"<VOUCHERTYPENAME>{vtype}</VOUCHERTYPENAME><VOUCHERNUMBER>{vtype[0]}{i}</VOUCHERNUMBER>"
                f"<DATE>{d}</DATE><PARTYLEDGERNAME>{cust}</PARTYLEDGERNAME><NARRATION>bench {i}</NARRATION>"
                f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{a}</LEDGERNAME><ISDEEMEDPOSITIVE>Yes</ISDEEMEDPOSITIVE>"
                f"<AMOUNT>-{amount}</AMOUNT></ALLLEDGERENTRIES.LIST>"
                f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{b}</LEDGERNAME><ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE>"
                f"<AMOUNT>{amount}</AMOUNT></ALLLEDGERENTRIES.LIST></VOUCHER></TALLYMESSAGE>\n"
            )
        f.write("</DATA></BODY></ENVELOPE>\n")


def parse_only(path: Path) -> tuple[int, float, float]:
    with open(path, "rb") as fh:
        adapter = detect_adapter(fh.read(8192))
    tracemalloc.start()
    t0 = time.perf_counter()
    with open(path, "rb") as fh:
        n = sum(1 for _ in adapter.iter_records(fh))
    elapsed = time.perf_counter() - t0
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return n, elapsed, peak / 1024 / 1024


async def m4_timings(db, snapshot_id) -> None:
    """M4 baseline: the explorer queries on the freshly ingested snapshot (plan M4 section 9, task T8)."""
    from app.m4 import explorer, queries

    async def timed(label, coro):
        t = time.perf_counter()
        result = await coro
        out.add_row(label, f"{time.perf_counter() - t:.3f}s")
        return result

    out = Table(title="M4 explorer timings")
    out.add_column("Query")
    out.add_column("Time", justify="right")
    rows = await timed("ledger_tb (trial balance, all ledgers)", queries.ledger_tb(db, snapshot_id))
    await timed("group tree", explorer.group_tree(db, snapshot_id, include_optional=False, include_cancelled=False))
    busiest = max(rows, key=lambda r: r.voucher_count)
    await timed(f"statement, first page ({busiest.voucher_count:,} lines in ledger)", explorer.statement(
        db, snapshot_id, busiest.ledger_id, date_from=None, date_to=None, cursor=None, limit=100,
        include_optional=False, include_cancelled=False))
    await timed("voucher register, first page", explorer.voucher_register(
        db, snapshot_id, vtype=None, date_from=None, date_to=None, ledger_id=None, min_amount=None, max_amount=None,
        narration=None, flags=None, cursor=None, limit=100, include_optional=False, include_cancelled=False))
    await timed("voucher register, narration search", explorer.voucher_register(
        db, snapshot_id, vtype=None, date_from=None, date_to=None, ledger_id=None, min_amount=None, max_amount=None,
        narration="bench 9999", flags=None, cursor=None, limit=100, include_optional=False, include_cancelled=False))
    await timed("cash day balances (busiest ledger)", queries.cash_day_balances(db, snapshot_id, {busiest.ledger_id}))
    console.print(out)


async def run(args: argparse.Namespace) -> None:
    workdir = Path(tempfile.mkdtemp(prefix="audit_bench_"))
    export = workdir / "bench.xml"
    t0 = time.perf_counter()
    write_synthetic_export(export, args.vouchers)
    console.print(f"Generated {args.vouchers:,} vouchers -> {export.stat().st_size / 1e6:.1f} MB "
                  f"in {time.perf_counter() - t0:.1f}s")

    n_records, parse_s, parse_peak_mb = parse_only(export)

    store = LocalFileStore(workdir / "store")
    content_sha = hashlib.sha256(export.read_bytes()).hexdigest()
    with open(export, "rb") as fh:
        uri = store.store(content_sha, fh)

    stage_times: dict[str, float] = {}
    last = [time.perf_counter(), "queued"]
    real_set_status = pipeline._set_status

    async def timed_set_status(job, status, db):
        now = time.perf_counter()
        stage_times[last[1]] = stage_times.get(last[1], 0.0) + (now - last[0])
        last[0], last[1] = now, status
        await real_set_status(job, status, db)

    pipeline._set_status = timed_set_status  # type: ignore[assignment]

    async with async_session_factory() as db:
        firm = Firm(name="Benchmark")
        db.add(firm)
        await db.flush()
        client = Client(firm_id=firm.id, name="Bench Client")
        db.add(client)
        await db.flush()
        eng = Engagement(firm_id=firm.id, client_id=client.id, fy_start=date(2024, 4, 1),
                         fy_end=date(2025, 3, 31), assessment_year="2025-26")
        db.add(eng)
        await db.flush()
        sf = SourceFile(firm_id=firm.id, engagement_id=eng.id, filename="bench.xml", sha256=content_sha,
                        size_bytes=export.stat().st_size, storage_uri=uri)
        db.add(sf)
        await db.flush()
        job = IngestionJob(source_file_id=sf.id, adapter_profile="pending", parser_version=PARSER_VERSION)
        db.add(job)
        await db.commit()

        t_all = time.perf_counter()
        await pipeline.run_ingestion_pipeline(job.id, db, store)
        total_s = time.perf_counter() - t_all
        stage_times[last[1]] = stage_times.get(last[1], 0.0) + (time.perf_counter() - last[0])
        await db.refresh(job)

        sizes = (await db.execute(text(
            "SELECT relname, pg_total_relation_size(oid) AS bytes FROM pg_class "
            "WHERE relname IN ('source_record','voucher','voucher_line','ledger','ledger_period_balance') "
            "ORDER BY bytes DESC"))).all()
        snap_id = (await db.execute(text("SELECT id FROM data_snapshot WHERE job_id = :j"), {"j": job.id})).scalar_one()

        tbl = Table(title=f"M1 benchmark - {args.vouchers:,} vouchers ({n_records:,} records)")
        tbl.add_column("Metric")
        tbl.add_column("Value", justify="right")
        tbl.add_row("File size", f"{export.stat().st_size / 1e6:.1f} MB")
        tbl.add_row("Parse only", f"{parse_s:.2f}s  ({n_records / parse_s:,.0f} rec/s)")
        tbl.add_row("Parse peak heap (tracemalloc)", f"{parse_peak_mb:.1f} MB")
        tbl.add_row("Pipeline total", f"{total_s:.2f}s  (gate: {job.gate_result})")
        for stage, secs in stage_times.items():
            if stage != "completed" and secs > 0.005:
                tbl.add_row(f"  stage {stage}", f"{secs:.2f}s")
        for name, nbytes in sizes:
            tbl.add_row(f"Table {name}", f"{nbytes / 1e6:.1f} MB")
        try:
            import psutil

            tbl.add_row("Process peak RSS (so far)", f"{psutil.Process().memory_info().peak_wset / 1e6:.0f} MB"
                        if hasattr(psutil.Process().memory_info(), "peak_wset")
                        else f"{psutil.Process().memory_info().rss / 1e6:.0f} MB (current)")
        except ImportError:
            tbl.add_row("Process RSS", "install psutil to record")
        console.print(tbl)

        if args.m4:
            await m4_timings(db, snap_id)

        if args.cleanup:
            await purge_snapshot(db, snap_id)
            await db.commit()
            console.print("Snapshot data removed (firm/engagement/job rows kept).")
    await engine.dispose()
    if not args.keep:
        for p in workdir.rglob("*"):
            if p.is_file():
                p.unlink()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--vouchers", type=int, default=10_000, help="10000 or 100000 are the plan's targets")
    ap.add_argument("--keep", action="store_true", help="keep the generated export file")
    ap.add_argument("--m4", action="store_true", help="also time the M4 explorer queries")
    ap.add_argument("--cleanup", action="store_true", help="delete the generated snapshot afterwards")
    asyncio.run(run(ap.parse_args()))
