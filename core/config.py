"""TRAVO configuration.

All settings come from environment variables prefixed TRAVO_ (or a local .env file).
Privacy guard: the model server and the API must bind to loopback addresses unless
explicitly overridden, so nothing is exposed to the shared network by accident.
"""
from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import quote_plus, urlparse

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}

# One folder can serve Windows and Linux on a dual-boot laptop: what differs on Linux goes in .env.linux.
ENV_FILES = (".env", ".env.linux") if sys.platform == "linux" else ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TRAVO_", env_file=ENV_FILES, extra="ignore")

    data_dir: Path = Path("../TRAVO-data")

    db_user: str = "travo"
    db_password: SecretStr = SecretStr("change-me")
    db_host: str = "127.0.0.1"
    db_port: int = 5432
    db_name: str = "travo"

    model_backend: Literal["llamacpp", "ollama"] = "llamacpp"
    model_base_url: str = "http://127.0.0.1:8080"
    model_context: int = 8192
    model_name: str = "qwen3.5-4b-q4_k_m"
    model_timeout_s: float = 120.0
    model_thinking: bool = False

    api_host: str = "127.0.0.1"
    api_port: int = 8000
    # Extra Host headers to accept once api_host is opened beyond loopback (ADR 021), comma-separated,
    # e.g. your laptop's LAN IP so your phone's requests are not refused by TrustedHostMiddleware.
    extra_hosts: str = ""

    # Escape hatch for a future private server over VPN. Off by default.
    allow_non_loopback: bool = False

    # Escalation to an external model (ADR 013). Off by default; needs a key too.
    allow_escalation: bool = False
    escalate_with_context: bool = False
    anthropic_api_key: SecretStr | None = None
    deepseek_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None  # free, fast cloud model (ADR 048); used on the server when the laptop is off
    # US dollars per million tokens, in and out, for the cost log. DeepSeek changes its prices: set yours if you use it.
    anthropic_price: tuple[float, float] | None = (2.0, 10.0)
    deepseek_price: tuple[float, float] | None = None
    groq_price: tuple[float, float] | None = (0.0, 0.0)  # free tier
    tavily_api_key: SecretStr | None = None  # live web search (ADR 014)
    home_country: str = "in"  # two letters: which "Kedarnath" or "Malviya Nagar" he probably means
    # Google Maps Platform key with "Places API (New)" and "Routes API" switched on (ADR 040). Without it: OpenStreetMap,
    # which has no ratings, reviews or traffic. TRAVO itself stops at the monthly limit, whatever Google would allow.
    google_places_key: SecretStr | None = None
    google_monthly_limit: int = 900
    auth_password: SecretStr | None = None  # set to require login (ADR 020); unset = open on localhost, as before
    tls_cert_file: str = ""  # self-signed cert for phone/LAN HTTPS (ADR 026); empty = plain HTTP
    tls_key_file: str = ""

    @field_validator("model_timeout_s")
    @classmethod
    def _positive_timeout(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("model_timeout_s must be positive")
        return v

    @model_validator(mode="after")
    def _loopback_only(self) -> "Settings":
        if self.allow_non_loopback:
            return self
        model_host = urlparse(self.model_base_url).hostname or ""
        for name, host in (("model_base_url", model_host), ("api_host", self.api_host), ("db_host", self.db_host)):
            if host not in LOOPBACK_HOSTS:
                raise ValueError(
                    f"{name} points at '{host}', which is not a loopback address. "
                    "TRAVO is local-only by default; set TRAVO_ALLOW_NON_LOOPBACK=true only for a private VPN setup."
                )
        return self

    database_url_override: str = ""  # a full Postgres URL (e.g. Neon) for the cloud; empty = build from the parts

    @property
    def database_url(self) -> str:
        if self.database_url_override:
            u = self.database_url_override
            return u.replace("postgresql://", "postgresql+psycopg://", 1) if u.startswith("postgresql://") and "+psycopg" not in u else u.replace("postgres://", "postgresql+psycopg://", 1)
        pw = quote_plus(self.db_password.get_secret_value())
        return f"postgresql+psycopg://{self.db_user}:{pw}@{self.db_host}:{self.db_port}/{self.db_name}"

    def escalation_key(self, provider: str) -> str | None:
        """The API key for an escalation provider ("anthropic", "deepseek" or "groq"), or None if unset."""
        secret = {"anthropic": self.anthropic_api_key, "deepseek": self.deepseek_api_key, "groq": self.groq_api_key}.get(provider)
        return secret.get_secret_value() if secret else None


@lru_cache
def get_settings() -> Settings:
    return Settings()
