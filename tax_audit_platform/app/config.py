"""Application settings (environment variables prefixed with ``AUDIT_`` or a ``.env`` file)."""
from decimal import Decimal
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AUDIT_", env_file=".env", extra="ignore")

    # Database
    database_url: str = "postgresql+asyncpg://audit:audit@localhost:5432/tax_audit"
    database_url_sync: str = "postgresql+psycopg://audit:audit@localhost:5432/tax_audit"

    # Redis (for Dramatiq)
    redis_url: str = "redis://localhost:6379/0"
    use_stub_broker: bool = False  # in-memory broker for tests / Redis-less dev

    # File storage
    file_storage_base: Path = Path("./storage/raw_files")
    max_upload_size_bytes: int = 500 * 1024 * 1024  # 500 MB

    # Ingestion
    ingestion_chunk_size: int = 5000
    ingestion_balance_tolerance: str = "0.00"

    # Security
    log_client_data: bool = False

    # Firm context (M2 §6.8): dev convenience header; switch off in prod
    allow_firm_header: bool = True
    # Frontend dev sign-in (contract §6L B1): e-mail only, no password; switch off in prod
    allow_dev_login: bool = True

    # Onboarding (M2 §6.5)
    client_lookup_provider: str = "manual"

    # Audit framework (M3)
    rules_path: Path = Path(__file__).resolve().parent.parent / "rules"
    enable_selftest: bool = False  # loads the 'selftest' pack and registers framework.selftest
    allow_unreviewed_rules: bool = True  # dev default; false in prod (CA gate, M3 §6.2)
    max_evidence_per_finding: int = 1000
    build_sha: str = ""  # appended to code_version

    # CORS (M2 T12 / frontend gap G1): comma-separated origins
    cors_origins: str = "http://localhost:5173"

    # CLI (identity headers sent to the API; see FRONTEND_API_CONTRACT 1.1)
    api_url: str = "http://localhost:8000"
    cli_user_id: str | None = None
    cli_firm_id: str | None = None

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def balance_tolerance(self) -> Decimal:
        return Decimal(self.ingestion_balance_tolerance)


settings = Settings()
