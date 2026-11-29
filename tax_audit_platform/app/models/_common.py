"""Shared column helpers so every model declares ids/timestamps identically."""
import uuid
from datetime import datetime
from decimal import Decimal  # noqa: F401  (re-exported for model modules)

from sqlalchemy import DateTime, Numeric, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column

# NULL (not JSON 'null') when a JSONB attribute is None.
JSON = JSONB(none_as_null=True)

# Money = NUMERIC(18,2); quantity = NUMERIC(18,4).  Never float.
MONEY = Numeric(18, 2)
QTY = Numeric(18, 4)


def uuid_pk() -> Mapped[uuid.UUID]:
    """UUID primary key. Generated client-side (so FKs can be wired before flush)
    with ``gen_random_uuid()`` as the server-side default for raw-SQL inserts."""
    return mapped_column(
        PgUUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )


def created_ts() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


def tstz(nullable: bool = True) -> Mapped[datetime | None]:
    return mapped_column(DateTime(timezone=True), nullable=nullable)
