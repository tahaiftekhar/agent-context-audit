"""Settings, read from environment variables (and a local `.env` file if present)."""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    # Field `github_token` is read from the variable GITHUB_TOKEN, and so on.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Either one URL, or the separate parts (how the AWS deployment passes them,
    # so the password can come from a secret store on its own).
    database_url: str | None = None
    db_host: str | None = None
    db_port: int = 5432
    db_name: str = "aca"
    db_user: str = "aca"
    db_password: SecretStr | None = None

    # SecretStr prints as '**********' if it is ever logged or put in an error.
    github_token: SecretStr | None = None
    github_api_url: str = "https://api.github.com"
    github_raw_url: str = "https://raw.githubusercontent.com"
    github_timeout_seconds: float = 10.0

    max_instruction_files: int = 200
    max_file_bytes: int = 256 * 1024
    max_total_bytes: int = 2 * 1024 * 1024

    token_estimator: str = "tiktoken"  # or "chars"

    job_timeout_seconds: float = 120.0
    worker_poll_seconds: float = 1.0
    report_reuse_minutes: int = 10
    report_ttl_days: int = 90

    # Bring-your-own-key suggestions. The models are the server's choice; the
    # key is the visitor's and is never a setting.
    anthropic_model: str = "claude-opus-5-5"
    openai_model: str = "gpt-6.3-astra"
    llm_timeout_seconds: float = 180.0
    llm_max_output_tokens: int = 16000
    llm_max_input_chars: int = 300_000
    llm_keepalive_seconds: float = 10.0

    # Per-IP limits per hour. 0 turns a limit off.
    rate_limit_reports_per_hour: int = 20
    rate_limit_suggestions_per_hour: int = 10
    rate_limit_salt: SecretStr | None = None
    # How many of our own proxies sit in front of the API (nginx in compose: 1;
    # CloudFront and the load balancer on AWS: 2). 0 ignores X-Forwarded-For.
    trusted_proxy_hops: int = 0
    max_request_bytes: int = 16 * 1024

    log_level: str = "INFO"

    def resolved_database_url(self) -> str | URL:
        if self.database_url:
            return self.database_url
        if self.db_host and self.db_password:
            # URL.create escapes special characters in the password correctly.
            return URL.create(
                "postgresql+psycopg",
                username=self.db_user,
                password=self.db_password.get_secret_value(),
                host=self.db_host,
                port=self.db_port,
                database=self.db_name,
            )
        raise RuntimeError("Set DATABASE_URL, or DB_HOST and DB_PASSWORD.")


@lru_cache
def get_settings() -> Settings:
    """Build the settings once and reuse them."""
    return Settings()
