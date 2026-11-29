"""Windows / Redis-less development server: the API plus an in-process Dramatiq worker.

    python scripts/dev_server.py [--port 8000]

Uses the in-memory stub broker (``AUDIT_USE_STUB_BROKER=true``) and starts a Dramatiq ``Worker``
thread in the same process, so uploads, audit runs, exports and agent runs are processed while you
use the web app. Development only: production runs the API and ``dramatiq app.worker.tasks``
separately against Redis.
"""
import argparse
import os
import sys
from pathlib import Path

os.environ["AUDIT_USE_STUB_BROKER"] = "true"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import dramatiq  # noqa: E402
import uvicorn  # noqa: E402

from app.worker import tasks  # noqa: E402,F401  (registers the actors on the stub broker)
from app.worker.broker import broker  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Enable automatic server reload",
    )
    args = parser.parse_args()

    worker = dramatiq.Worker(broker, worker_threads=2)
    worker.start()
    try:
        uvicorn.run("app.main:app", host=args.host, port=args.port, log_level="info",reload=args.reload)
    finally:
        worker.stop()


if __name__ == "__main__":
    main()
