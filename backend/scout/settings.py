"""Application settings, mode gates, budgets, pricing and retention configuration."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


@dataclass(frozen=True)
class ModelPricing:
    """Versioned model pricing table entry (USD per 1M tokens)."""

    model_id: str
    input_per_million_usd: float | None
    output_per_million_usd: float | None
    currency: str = "USD"
    effective_date: str = "2026-12-01"


# Versioned pricing table; unknown models report None ("unknown") rather than fabricated spend.
MODEL_PRICING_TABLE: dict[str, ModelPricing] = {
    "gemini-2.5-flash": ModelPricing(
        model_id="gemini-2.5-flash",
        input_per_million_usd=0.0,
        output_per_million_usd=0.0,
    ),
    "gemini-2.5-pro": ModelPricing(
        model_id="gemini-2.5-pro",
        input_per_million_usd=1.25,
        output_per_million_usd=10.00,
    ),
    "gemini-2.0-flash": ModelPricing(
        model_id="gemini-2.0-flash",
        input_per_million_usd=0.0,
        output_per_million_usd=0.0,
    ),
    "claude-sonnet-4-20250514": ModelPricing(
        model_id="claude-sonnet-4-20250514",
        input_per_million_usd=3.00,
        output_per_million_usd=15.00,
    ),
    "claude-3-7-sonnet-20250219": ModelPricing(
        model_id="claude-3-7-sonnet-20250219",
        input_per_million_usd=3.00,
        output_per_million_usd=15.00,
    ),
    "claude-3-5-haiku-20241022": ModelPricing(
        model_id="claude-3-5-haiku-20241022",
        input_per_million_usd=0.80,
        output_per_million_usd=4.00,
    ),
    "gpt-4.1-mini": ModelPricing(
        model_id="gpt-4.1-mini",
        input_per_million_usd=0.40,
        output_per_million_usd=1.60,
    ),
    "gpt-4o-mini": ModelPricing(
        model_id="gpt-4o-mini",
        input_per_million_usd=0.15,
        output_per_million_usd=0.60,
    ),
    "llama-3.3-70b-versatile": ModelPricing(
        model_id="llama-3.3-70b-versatile",
        input_per_million_usd=0.59,
        output_per_million_usd=0.79,
    ),
    "scripted-offline-v1": ModelPricing(
        model_id="scripted-offline-v1",
        input_per_million_usd=0.0,
        output_per_million_usd=0.0,
    ),
}


def estimate_token_cost_usd(
    model_id: str,
    input_tokens: int,
    output_tokens: int,
) -> float | None:
    """Return estimated cost in USD, or None when model pricing is unknown."""
    entry = MODEL_PRICING_TABLE.get(model_id)
    if entry is None or entry.input_per_million_usd is None or entry.output_per_million_usd is None:
        return None
    cost = (input_tokens / 1_000_000.0) * entry.input_per_million_usd + (
        output_tokens / 1_000_000.0
    ) * entry.output_per_million_usd
    return round(cost, 6)


class Settings(BaseSettings):
    """Strongly typed local workstation settings."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Server & runtime
    scout_env: Literal["local", "test"] = "local"
    scout_host: str = "127.0.0.1"
    scout_port: int = 8000
    scout_static_dir: Path = Path("web/out")
    scout_samples_dir: Path = Path("samples")
    scout_public_base_url: str = "http://127.0.0.1:8000"
    scout_allowed_hosts: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["127.0.0.1", "localhost", "testserver"]
    )

    # PostgreSQL
    scout_database_url: str = "postgresql+psycopg://scout:scout_local_dev@127.0.0.1:5432/scout"

    # Security & sessions
    scout_secret_key: SecretStr = SecretStr("dev-only-change-via-make-setup-0000000000")
    scout_backup_passphrase: SecretStr = SecretStr("dev-only-backup-key-change-me")
    scout_session_ttl_hours: int = 24
    scout_cookie_secure: bool = False
    scout_setup_code_file: Path = Path(".scout_setup_code")
    scout_backup_dir: Path = Path("backups")

    # Hosted reviewer invitations (strictly opt-in; off by default for local-only flow)
    scout_reviewer_invites_enabled: bool = False
    scout_reviewer_default_max_live_runs: int = 0
    scout_reviewer_default_ttl_hours: int = 168
    scout_reviewer_default_max_sessions: int = 25
    scout_reviewer_session_ttl_hours: int = 12

    @field_validator("scout_allowed_hosts", mode="before")
    @classmethod
    def _parse_allowed_hosts(cls, value: object) -> object:
        """Accept either a JSON list or a comma-separated host string in .env."""
        if isinstance(value, str):
            trimmed = value.strip()
            if not trimmed:
                return ["127.0.0.1", "localhost", "testserver"]
            if trimmed.startswith("["):
                import json

                parsed = json.loads(trimmed)
                if isinstance(parsed, list):
                    return [str(h).strip() for h in parsed if str(h).strip()]
            return [h.strip() for h in trimmed.split(",") if h.strip()]
        return value

    # Execution mode
    scout_default_mode: Literal["offline_demo", "live_research"] = "offline_demo"
    scout_allow_live_research: bool = False
    scout_default_live_provider: Literal["adzuna", "headcount_labs"] = "adzuna"

    # Live provider credentials (worker-only at runtime)
    scout_llm_provider: Literal["auto", "gemini", "anthropic", "openai", "groq"] = "auto"
    gemini_api_key: SecretStr = SecretStr("")
    google_api_key: SecretStr = SecretStr("")
    scout_gemini_model: str = "gemini-2.5-flash"
    anthropic_api_key: SecretStr = SecretStr("")
    scout_claude_model: str = "claude-sonnet-4-20250514"
    openai_api_key: SecretStr = SecretStr("")
    scout_openai_model: str = "gpt-4.1-mini"
    groq_api_key: SecretStr = SecretStr("")
    scout_groq_model: str = "llama-3.3-70b-versatile"
    scout_fallback_model: str = ""
    adzuna_app_id: SecretStr = SecretStr("")
    adzuna_app_key: SecretStr = SecretStr("")
    scout_adzuna_base_url: str = "https://api.adzuna.com"
    headcount_labs_api_key: SecretStr = SecretStr("")
    scout_headcount_labs_base_url: str = "https://api.headcountlabs.com"
    scout_headcount_labs_min_interval_sec: float = 1.05

    # Bounded search & analysis budgets
    scout_default_target_postings: int = 40
    scout_default_lookback_days: int = 30
    scout_max_lookback_days: int = 60
    scout_default_page_size: int = 50
    scout_max_pages_per_round: int = 2
    scout_max_expansions: int = 2
    scout_max_rows_per_run: int = 300
    scout_max_model_calls_per_run: int = 30
    scout_max_run_cost_usd: float = 1.50
    scout_max_daily_cost_usd: float = 10.00
    scout_batch_size: int = 25
    scout_batch_token_budget: int = 12_000
    scout_batch_concurrency: int = 3
    scout_sequential_analysis: bool = False

    # Worker lease & polling
    scout_worker_poll_interval_sec: float = 0.5
    scout_worker_lease_seconds: int = 120
    scout_worker_heartbeat_seconds: int = 10
    scout_worker_max_retries: int = 3
    scout_min_free_disk_mb: int = 256

    # HTTP deadlines & retries
    scout_http_connect_timeout_sec: float = 5.0
    scout_http_read_timeout_sec: float = 20.0
    scout_http_max_transient_retries: int = 2

    # Data retention & privacy
    scout_snippet_retention_days: int = 7
    scout_run_retention_days: int = 30
    scout_pause_expiry_hours: int = 72
    scout_backup_retention_count: int = 7

    # Telemetry strictly off by default
    langchain_tracing_v2: bool = False

    @property
    def public_base_url_clean(self) -> str:
        """Return configured public base URL without a trailing slash."""
        cleaned = self.scout_public_base_url.strip().rstrip("/")
        return cleaned or f"http://{self.scout_host}:{self.scout_port}"

    @property
    def effective_allowed_hosts(self) -> set[str]:
        """Allowed Host/Origin hostnames combining SCOUT_ALLOWED_HOSTS and SCOUT_PUBLIC_BASE_URL."""
        hosts = {
            h.strip().lower().split(":")[0]
            for h in self.scout_allowed_hosts
            if isinstance(h, str) and h.strip()
        }
        parsed = urlparse(self.public_base_url_clean)
        if parsed.hostname:
            hosts.add(parsed.hostname.lower())
        return hosts

    @property
    def psycopg_dsn(self) -> str:
        """Convert SQLAlchemy psycopg URL into raw libpq/psycopg3 DSN."""
        url = self.scout_database_url
        if url.startswith("postgresql+psycopg://"):
            return "postgresql://" + url.removeprefix("postgresql+psycopg://")
        if url.startswith("postgresql+asyncpg://"):
            return "postgresql://" + url.removeprefix("postgresql+asyncpg://")
        return url

    @property
    def resolved_gemini_api_key(self) -> str:
        """Return configured Gemini API key (accepts either GEMINI_API_KEY or GOOGLE_API_KEY)."""
        return (
            self.gemini_api_key.get_secret_value().strip()
            or self.google_api_key.get_secret_value().strip()
        )

    @property
    def resolved_llm_provider(self) -> Literal["gemini", "anthropic", "openai", "groq"]:
        """Resolve active live LLM provider (explicit setting, else auto-detect from keys)."""
        if self.scout_llm_provider in {"gemini", "anthropic", "openai", "groq"}:
            return self.scout_llm_provider
        if self.resolved_gemini_api_key:
            return "gemini"
        if self.anthropic_api_key.get_secret_value().strip():
            return "anthropic"
        if self.openai_api_key.get_secret_value().strip():
            return "openai"
        if self.groq_api_key.get_secret_value().strip():
            return "groq"
        return "gemini"

    @property
    def active_live_model_id(self) -> str:
        """Return configured model ID for the active live LLM provider."""
        prov = self.resolved_llm_provider
        if prov == "gemini":
            return self.scout_gemini_model
        if prov == "openai":
            return self.scout_openai_model
        if prov == "groq":
            return self.scout_groq_model
        return self.scout_claude_model

    @property
    def llm_credentials_configured(self) -> bool:
        """True when the active LLM provider API key is configured."""
        prov = self.resolved_llm_provider
        if prov == "gemini":
            return bool(self.resolved_gemini_api_key)
        if prov == "openai":
            return bool(self.openai_api_key.get_secret_value().strip())
        if prov == "groq":
            return bool(self.groq_api_key.get_secret_value().strip())
        return bool(self.anthropic_api_key.get_secret_value().strip())

    @property
    def adzuna_credentials_configured(self) -> bool:
        """True when both ADZUNA_APP_ID and ADZUNA_APP_KEY are configured."""
        return bool(
            self.adzuna_app_id.get_secret_value().strip()
            and self.adzuna_app_key.get_secret_value().strip()
        )

    @property
    def headcount_labs_credentials_configured(self) -> bool:
        """True when HEADCOUNT_LABS_API_KEY is configured."""
        return bool(self.headcount_labs_api_key.get_secret_value().strip())

    def provider_credentials_configured(self, provider_id: str) -> bool:
        """Return whether credentials exist for a specific live jobs provider."""
        if provider_id == "adzuna":
            return self.adzuna_credentials_configured
        if provider_id == "headcount_labs":
            return self.headcount_labs_credentials_configured
        return False

    def live_provider_readiness(self) -> dict[str, bool]:
        """Per-provider worker credential readiness (booleans only, zero secrets)."""
        return {
            "adzuna": self.adzuna_credentials_configured,
            "headcount_labs": self.headcount_labs_credentials_configured,
        }

    @property
    def live_credentials_configured(self) -> bool:
        """True when the active LLM key and at least one live jobs provider are configured."""
        return self.llm_credentials_configured and (
            self.adzuna_credentials_configured or self.headcount_labs_credentials_configured
        )

    def live_research_ready_for(self, provider_id: str) -> bool:
        """True only when live mode is enabled AND both LLM and chosen jobs provider keys exist."""
        return (
            self.scout_allow_live_research
            and self.llm_credentials_configured
            and self.provider_credentials_configured(provider_id)
        )

    @property
    def live_research_ready(self) -> bool:
        """True only when live mode is explicitly enabled AND keys exist."""
        return self.scout_allow_live_research and self.live_credentials_configured

    def public_outbound_disclosure(
        self,
        worker_live_ready: bool | None = None,
        worker_llm_ready: bool | None = None,
        worker_provider_readiness: dict[str, bool] | None = None,
        worker_default_live_provider: str | None = None,
        worker_llm_provider: str | None = None,
        worker_model_id: str | None = None,
    ) -> dict[str, object]:
        """Describe outbound destinations and fields sent in live mode (no secrets)."""
        provider_kind = worker_llm_provider or self.resolved_llm_provider
        model_id = worker_model_id or self.active_live_model_id
        default_live_provider = (
            worker_default_live_provider
            if worker_default_live_provider in {"adzuna", "headcount_labs"}
            else self.scout_default_live_provider
        )
        llm_fields = [
            "minimized_hiring_request_without_contact_pii",
            "clarification_answers",
            "stripped_job_titles_and_snippets_for_extraction",
            "computed_fact_ids_for_brief_phrasing",
        ]
        llm_dest_map: dict[str, dict[str, object]] = {
            "gemini": {
                "provider": "Google Gemini",
                "endpoint": "https://generativelanguage.googleapis.com/v1beta/models",
                "fields_sent": llm_fields,
            },
            "anthropic": {
                "provider": "Anthropic Claude",
                "endpoint": "https://api.anthropic.com/v1/messages",
                "fields_sent": llm_fields,
            },
            "openai": {
                "provider": "OpenAI",
                "endpoint": "https://api.openai.com/v1/chat/completions",
                "fields_sent": llm_fields,
            },
            "groq": {
                "provider": "Groq",
                "endpoint": "https://api.groq.com/openai/v1/chat/completions",
                "fields_sent": llm_fields,
            },
        }
        llm_dest = llm_dest_map.get(provider_kind, llm_dest_map["anthropic"])
        llm_ready = (
            bool(worker_llm_ready)
            if worker_llm_ready is not None
            else (
                bool(worker_live_ready)
                if worker_live_ready is not None and worker_provider_readiness is None
                else self.llm_credentials_configured
            )
        )
        if worker_provider_readiness is not None:
            adzuna_ready = bool(worker_provider_readiness.get("adzuna", False))
            hcl_ready = bool(worker_provider_readiness.get("headcount_labs", False))
        elif worker_live_ready is not None:
            # Backward compatibility with older heartbeats that only emitted a single boolean.
            adzuna_ready = bool(worker_live_ready)
            hcl_ready = self.headcount_labs_credentials_configured
        else:
            adzuna_ready = self.adzuna_credentials_configured
            hcl_ready = self.headcount_labs_credentials_configured

        creds_ready = (
            bool(worker_live_ready)
            if worker_live_ready is not None and worker_provider_readiness is None
            else (llm_ready and (adzuna_ready or hcl_ready))
        )

        adzuna_dest: dict[str, object] = {
            "provider_id": "adzuna",
            "provider": "Adzuna Jobs API",
            "endpoint": f"{self.scout_adzuna_base_url}/v1/api/jobs/{{country}}/search/{{page}}",
            "fields_sent": [
                "country",
                "approved_search_query",
                "normalized_location",
                "max_days_old",
                "page",
                "results_per_page",
            ],
            "attribution": "Job listings powered by The Adzuna API (https://www.adzuna.co.uk/)",
            "attribution_url": "https://www.adzuna.co.uk/",
            "rate_limits": "Subject to your Adzuna developer key tier.",
            "license_note": (
                "Adzuna API terms require visible attribution and cap local snippet retention."
            ),
        }
        hcl_dest: dict[str, object] = {
            "provider_id": "headcount_labs",
            "provider": "Headcount Labs Jobs API",
            "endpoint": f"{self.scout_headcount_labs_base_url}/v1/jobs",
            "fields_sent": [
                "country",
                "title",
                "city_or_state_location",
                "posted_since",
                "currentness=current",
                "limit",
                "cursor",
            ],
            "attribution": (
                "Job data: Headcount Labs (https://headcountlabs.com), ODbL 1.0. "
                "Job descriptions belong to their employers. "
                "Location data © OpenStreetMap contributors and Overture Maps."
            ),
            "attribution_url": "https://headcountlabs.com/license/",
            "rate_limits": (
                "Free account: 100,000 returned records/UTC month, 1,000 requests/UTC day, "
                "1 request/second (no paid usage required)."
            ),
            "license_note": (
                "Structured job metadata is licensed under ODbL 1.0 with attribution; "
                "employer-owned job description text is excluded from client handoff exports."
            ),
        }

        providers_map: dict[str, dict[str, object]] = {
            "adzuna": {
                "provider_id": "adzuna",
                "display_name": "Adzuna Jobs API",
                "credentials_configured": adzuna_ready,
                "ready": self.scout_allow_live_research and llm_ready and adzuna_ready,
                "required_env_vars": ["ADZUNA_APP_ID", "ADZUNA_APP_KEY"],
                "destination": adzuna_dest,
            },
            "headcount_labs": {
                "provider_id": "headcount_labs",
                "display_name": "Headcount Labs Jobs API",
                "credentials_configured": hcl_ready,
                "ready": self.scout_allow_live_research and llm_ready and hcl_ready,
                "required_env_vars": ["HEADCOUNT_LABS_API_KEY"],
                "destination": hcl_dest,
            },
        }
        default_jobs_dest = (
            hcl_dest if default_live_provider == "headcount_labs" else adzuna_dest
        )
        return {
            "offline_demo": {
                "outbound_network": False,
                "api_keys_required": False,
                "description": (
                    "Deterministic local fixtures running the full LangGraph pipeline, "
                    "PostgreSQL persistence, pause/resume protocol, calculators and renderers "
                    "with zero outbound requests."
                ),
            },
            "live_research": {
                "enabled": self.scout_allow_live_research,
                "credentials_configured": creds_ready,
                "llm_credentials_configured": llm_ready,
                "ready": self.scout_allow_live_research and creds_ready,
                "default_live_provider": default_live_provider,
                "llm_provider": provider_kind,
                "model_id": model_id,
                "fallback_model_id": self.scout_fallback_model or None,
                "llm_destination": llm_dest,
                "providers": providers_map,
                "destinations": [default_jobs_dest, llm_dest],
                "limits": {
                    "max_rows_per_run": self.scout_max_rows_per_run,
                    "max_model_calls_per_run": self.scout_max_model_calls_per_run,
                    "max_run_cost_usd": self.scout_max_run_cost_usd,
                    "max_daily_cost_usd": self.scout_max_daily_cost_usd,
                },
            },
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached process settings."""
    return Settings()


def clear_settings_cache() -> None:
    """Clear settings cache (used in tests and config reload)."""
    get_settings.cache_clear()
