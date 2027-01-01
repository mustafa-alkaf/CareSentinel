"""Environment-backed application settings."""

import json
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import make_url

if TYPE_CHECKING:
    from zoneinfo import ZoneInfo

# apps/api/app/core/config.py -> the repository root is four levels up. Installed elsewhere
# (the Docker image keeps the code in /app), there is no repository: every path that depends
# on it must then come from the environment, as the image's Dockerfile does.
_HERE = Path(__file__).resolve()
REPOSITORY_ROOT = _HERE.parents[4] if len(_HERE.parents) > 4 else Path.cwd()


class Settings(BaseSettings):
    """Validated configuration loaded from environment variables or `.env`."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=True)

    APP_NAME: str = "CareSentinel API"
    APP_ENV: str = "development"
    APP_DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"
    DATABASE_URL: str = "postgresql+psycopg://caresentinel:caresentinel-dev@localhost:5432/caresentinel"
    DATABASE_ECHO: bool = False
    # Every endpoint here is a synchronous function, so it runs in a worker thread and holds a
    # database connection for the whole request. The number of threads allowed to serve requests
    # at once is therefore set *to* the pool size (see app/main.py): a request that has to wait
    # should wait a moment for a thread, not thirty seconds for a connection and then fail.
    # E4 found this the hard way — at four times the realistic load the pool's default of 5 plus
    # 10 overflow ran out and requests died of a pool timeout (docs/e4-load.md).
    DATABASE_POOL_SIZE: int = 20
    # A request in flight needs **two** connections, not one: its own session, and the audit
    # event the middleware writes for it — which happens while the request's own session is still
    # open, as E4 discovered when the audit writes were the ones that timed out. So the overflow
    # is at least the pool size, and a validator below refuses a configuration where it is not.
    DATABASE_MAX_OVERFLOW: int = 20
    # Fail fast rather than after SQLAlchemy's default of 30 seconds. A caller who cannot be
    # served would rather be told now.
    DATABASE_POOL_TIMEOUT_SECONDS: float = 10.0
    CORS_ORIGINS: Annotated[list[str], NoDecode] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    LOG_LEVEL: str = "INFO"

    # Public symptom-disease dataset, and the baseline model trained from it by
    # `python -m scripts.train_baseline` (a build artifact, never committed).
    SYMPTOM_DATA_DIR: Path = REPOSITORY_ROOT / "data" / "symptom-disease"
    #: The combined condition knowledge base (DDXPlus, the Columbia disease-symptom database and
    #: the original symptom-disease set), built by scripts/build_condition_kb.py.
    CONDITION_KB_DIR: Path = REPOSITORY_ROOT / "data" / "conditions"
    BASELINE_MODEL_PATH: Path = REPOSITORY_ROOT / "apps" / "api" / "artifacts" / "baseline-svc.pkl"
    # The retrained, calibrated model from `python -m scripts.train_symptom_model`, with the
    # report that justifies it. Both are build artifacts and are never committed.
    SYMPTOM_MODEL_PATH: Path = REPOSITORY_ROOT / "apps" / "api" / "artifacts" / "symptom-model.pkl"
    SYMPTOM_MODEL_REPORT_PATH: Path = REPOSITORY_ROOT / "apps" / "api" / "artifacts" / "symptom-model.json"
    # ICD-10-CM diagnosis codes (public domain), loaded by `python -m scripts.import_icd10`.
    ICD10_DATA_PATH: Path = REPOSITORY_ROOT / "data" / "icd10cm" / "icd10cm-2027.csv.gz"
    ICD10_RELEASE: str = "2027"
    ICD10_COMMON_CODES_PATH: Path = REPOSITORY_ROOT / "data" / "icd10cm" / "common-primary-care.txt"
    FORMULARY_PATH: Path = REPOSITORY_ROOT / "data" / "formulary" / "formulary.json"
    LAB_CATALOGUE_PATH: Path = REPOSITORY_ROOT / "data" / "labs" / "catalogue.json"
    # Deterministic red-flag triage rules, reviewed as YAML rather than as code.
    RED_FLAG_RULES_PATH: Path = REPOSITORY_ROOT / "data" / "triage" / "red-flags.yaml"
    # How soon each of the dataset's 41 conditions warrants being seen, so a classifier that
    # names a condition can be compared with a system that names an urgency.
    CONDITION_URGENCY_PATH: Path = REPOSITORY_ROOT / "data" / "triage" / "condition-urgency.yaml"
    # Syndrome groups counted by surveillance, and the privacy policy applied to those counts.
    SYNDROME_DEFINITIONS_PATH: Path = REPOSITORY_ROOT / "data" / "surveillance" / "syndromes.yaml"
    # Key for the one-way digests that let surveillance count the same visit once without keeping
    # any link back to it. Its only power is that: two digests made with the same key can be
    # compared, and nothing else. Set it per deployment anyway — with the default below, somebody
    # holding this repository and a *known* visit id could confirm that the visit was counted.
    SURVEILLANCE_DIGEST_KEY: str = "caresentinel-development-surveillance-key"
    # Clinical vignettes for the E1 triage experiment.
    VIGNETTES_PATH: Path = REPOSITORY_ROOT / "data" / "vignettes" / "vignettes.yaml"
    E1_REPORT_PATH: Path = REPOSITORY_ROOT / "apps" / "api" / "artifacts" / "e1-triage.json"
    E3_REPORT_PATH: Path = REPOSITORY_ROOT / "apps" / "api" / "artifacts" / "e3-detection.json"

    # OpenID Connect (Keycloak). Tokens are validated locally against the issuer's signing keys.
    OIDC_ISSUER: str = "http://localhost:8080/realms/caresentinel"
    OIDC_AUDIENCE: str = "caresentinel-api"
    # Optional internal URL for signing keys, e.g. http://keycloak:8080/... inside Docker,
    # where the public issuer hostname is not reachable. Defaults to the issuer's certs endpoint.
    OIDC_JWKS_URL: str | None = None

    # Clinic operations. Schedules are defined in this IANA time zone; timestamps are stored in UTC.
    CLINIC_TIMEZONE: str = "UTC"
    BOOKING_HORIZON_DAYS: int = 60

    # Language models. Everything runs locally through Ollama; nothing clinical leaves the machine.
    # `auto` uses Ollama when it is running with the configured models installed, and otherwise
    # falls back to deterministic offline answers, so the system runs with nothing installed.
    # `ollama` insists on a model — what the experiments set, so a missing model fails loudly
    # instead of quietly becoming a template answer in a results table. `stub` never uses one.
    LLM_BACKEND: str = "auto"
    OLLAMA_URL: str = "http://localhost:11434"
    LLM_MODEL: str = "llama3.1:8b"
    LLM_EMBEDDING_MODEL: str = "nomic-embed-text"
    # Per-task overrides, as JSON: {"symptom_extraction": "qwen2.5:3b"}. Pulling a symptom out of
    # a sentence does not need the model that explains a triage decision.
    LLM_TASK_MODELS: Annotated[dict[str, str], NoDecode] = {}
    LLM_TIMEOUT_SECONDS: float = 120.0
    # Keep the prompt and the answer, redacted, in the call log. Needed to evaluate and debug the
    # assistant; a deployment that would rather keep neither sets this to false.
    LLM_LOG_TEXT: bool = True

    # Send HSTS, which is meaningless over plain HTTP and pins a browser to HTTPS for a host
    # that may not serve it. A deployment behind a TLS terminator sets this; a laptop does not.
    HTTPS_ONLY: bool = False
    # FastAPI's interactive documentation loads Swagger UI from a CDN, which is why it has a
    # content security policy of its own. A production deployment turns it off.
    API_DOCS_ENABLED: bool = True

    # Rate limits for the calls that occupy the local language model, and for the public
    # symptom checker, which anybody can reach. Counted per process; see app/core/limits.py for
    # what that does and does not defend against.
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_WINDOW_SECONDS: float = 300.0
    # Well above a person working quickly, well below a loop. A clinician asking the copilot
    # every ten seconds for five minutes straight stays inside this.
    RATE_LIMIT_ASSISTANT_REQUESTS: int = 30
    # The anonymous symptom checker, keyed by network address, which is the only thing known
    # about a caller who has not signed in.
    RATE_LIMIT_PUBLIC_REQUESTS: int = 20

    # OpenTelemetry tracing is enabled only when an OTLP endpoint is configured.
    OTEL_EXPORTER_OTLP_ENDPOINT: str | None = None
    OTEL_SERVICE_NAME: str = "caresentinel-api"

    @model_validator(mode="after")
    def validate_pool_has_room_for_the_audit_writes(self) -> "Settings":
        if self.DATABASE_MAX_OVERFLOW < self.DATABASE_POOL_SIZE:
            raise ValueError(
                "DATABASE_MAX_OVERFLOW must be at least DATABASE_POOL_SIZE: a request in flight "
                "holds its own connection while the audit event for it is written on another."
            )
        return self

    @field_validator("RATE_LIMIT_ASSISTANT_REQUESTS", "RATE_LIMIT_PUBLIC_REQUESTS")
    @classmethod
    def validate_allowance(cls, value: int) -> int:
        if value < 1:
            raise ValueError("A rate limit must permit at least one request; set RATE_LIMIT_ENABLED=false to disable")
        return value

    @field_validator("CLINIC_TIMEZONE")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"Unknown time zone: {value}") from exc
        return value

    @property
    def clinic_zone(self) -> "ZoneInfo":
        from zoneinfo import ZoneInfo

        return ZoneInfo(self.CLINIC_TIMEZONE)

    @property
    def oidc_jwks_url(self) -> str:
        return self.OIDC_JWKS_URL or f"{self.OIDC_ISSUER.rstrip('/')}/protocol/openid-connect/certs"

    @field_validator("API_V1_PREFIX")
    @classmethod
    def validate_prefix(cls, value: str) -> str:
        if not value.startswith("/") or value.endswith("/"):
            raise ValueError("API_V1_PREFIX must start with '/' and must not end with '/'")
        return value

    @field_validator("DATABASE_URL")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        url = make_url(value)
        if url.get_backend_name() not in {"postgresql", "sqlite"}:
            raise ValueError("DATABASE_URL must use PostgreSQL (SQLite is permitted for tests)")
        return value

    @field_validator("LLM_BACKEND")
    @classmethod
    def validate_llm_backend(cls, value: str) -> str:
        if value.lower() not in {"auto", "ollama", "stub"}:
            raise ValueError("LLM_BACKEND must be one of: auto, ollama, stub")
        return value.lower()

    @field_validator("LLM_TASK_MODELS", mode="before")
    @classmethod
    def parse_task_models(cls, value: object) -> object:
        if isinstance(value, str):
            if not value.strip():
                return {}
            parsed = json.loads(value)
            if not isinstance(parsed, dict):
                raise ValueError("LLM_TASK_MODELS must be a JSON object of task -> model name")
            return {str(task): str(model) for task, model in parsed.items()}
        return value

    @field_validator("LLM_TASK_MODELS")
    @classmethod
    def validate_task_models(cls, value: dict[str, str]) -> dict[str, str]:
        from app.llm.types import Task

        known = {task.value for task in Task}
        unknown = sorted(set(value) - known)
        if unknown:
            raise ValueError(f"LLM_TASK_MODELS names unknown tasks: {', '.join(unknown)}")
        return value

    @field_validator("SURVEILLANCE_DIGEST_KEY")
    @classmethod
    def validate_digest_key(cls, value: str) -> str:
        if len(value.strip()) < 16:
            raise ValueError("SURVEILLANCE_DIGEST_KEY should be at least 16 characters")
        return value

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> object:
        if isinstance(value, str):
            if value.lstrip().startswith("["):
                parsed = json.loads(value)
                return parsed
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    """Return one cached settings instance per process."""
    return Settings()
