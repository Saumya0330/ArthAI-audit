"""Seed a dev firm, user, NON-CORPORATE client (partnership firm), GSTIN, engagement and partners.

    python scripts/seed_dev.py [--fy 2025-26]

All identifiers are SYNTHETIC (format- and checksum-valid, belonging to no real person).
Idempotent: firm/user/client/GSTIN/members are matched by name/email/PAN and not duplicated; the
engagement is created only if the client has none for that financial year.
"""
import argparse
import asyncio
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.db.engine import async_session_factory, engine  # noqa: E402
from app.models.onboarding import ClientGstRegistration, EngagementMember  # noqa: E402
from app.models.tenancy import AppUser, Client, Engagement, Firm  # noqa: E402
from app.onboarding.validators import derive_fy, gstin_check_char  # noqa: E402

DEV_PAN = "AABFD1234Q"  # synthetic; 4th character 'F' = firm
DEV_STATE = "27"  # Maharashtra


def synthetic_gstin(pan: str, state: str = DEV_STATE) -> str:
    first14 = f"{state}{pan}1Z"
    return first14 + gstin_check_char(first14)


async def seed(fy_label: str) -> dict[str, str]:
    async with async_session_factory() as db:
        firm = (await db.execute(select(Firm).where(Firm.name == "Dev CA Firm"))).scalars().first()
        if firm is None:
            firm = Firm(name="Dev CA Firm")
            db.add(firm)
            await db.flush()

        user = (await db.execute(
            select(AppUser).where(AppUser.firm_id == firm.id, AppUser.email == "auditor@dev.local")
        )).scalars().first()
        if user is None:
            user = AppUser(firm_id=firm.id, email="auditor@dev.local", role="auditor")
            db.add(user)

        client = (await db.execute(
            select(Client).where(Client.firm_id == firm.id, Client.pan == DEV_PAN)
        )).scalars().first()
        if client is None:
            client = Client(
                firm_id=firm.id, name="Dev Traders (Partnership)", pan=DEV_PAN, pan_holder_type="F",
                constitution="partnership_firm", state_code=DEV_STATE, gst_registration_status="registered",
                nature_of_business="Trading", onboarding_status="complete",
            )
            db.add(client)
        await db.flush()

        gstin = synthetic_gstin(DEV_PAN)
        has_gstin = (await db.execute(
            select(ClientGstRegistration.id).where(
                ClientGstRegistration.client_id == client.id, ClientGstRegistration.gstin == gstin
            )
        )).first()
        if not has_gstin:
            db.add(ClientGstRegistration(
                firm_id=firm.id, client_id=client.id, gstin=gstin, state_code=DEV_STATE, is_primary=True,
            ))

        fy = derive_fy(fy_label=fy_label)
        if not fy.valid:
            raise SystemExit(f"Invalid --fy: {fy.errors[0].message}")
        engagement = (await db.execute(
            select(Engagement).where(
                Engagement.client_id == client.id, Engagement.fy_start == fy.fy_start, Engagement.status != "archived"
            )
        )).scalars().first()
        if engagement is None:
            engagement = Engagement(
                firm_id=firm.id, client_id=client.id, fy_start=fy.fy_start, fy_end=fy.fy_end,
                assessment_year=fy.assessment_year, fy_label=fy.fy_label, rule_pack=fy.rule_pack,
            )
            db.add(engagement)
            await db.flush()

        existing = {
            n for (n,) in (await db.execute(
                select(EngagementMember.name).where(EngagementMember.engagement_id == engagement.id)
            )).all()
        }
        for name, share in (("Dev Partner One", "60"), ("Dev Partner Two", "40")):
            if name not in existing:
                db.add(EngagementMember(
                    firm_id=firm.id, engagement_id=engagement.id, name=name, role="partner",
                    profit_share_pct=Decimal(share), is_working_partner=True,
                ))
        await db.commit()
        return {
            "firm_id": str(firm.id), "user_id": str(user.id), "client_id": str(client.id),
            "engagement_id": str(engagement.id), "gstin (synthetic)": gstin,
        }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fy", default="2024-25", help="financial year label, e.g. 2025-26")
    args = parser.parse_args()
    try:
        ids = await seed(args.fy)
    finally:
        await engine.dispose()
    for k, v in ids.items():
        print(f"{k:18} {v}")
    print(f"\nExport AUDIT_CLI_USER_ID={ids['user_id']} then:")
    print(f"  audit engagement readiness {ids['engagement_id']}")
    print(f"  audit ingest <file> --engagement {ids['engagement_id']}")


if __name__ == "__main__":
    asyncio.run(main())
