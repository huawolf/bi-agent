"""Environment-driven API settings."""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    control_database_url: str = "sqlite:///./var/control.db"
    duckdb_path: Path = Path("./var/analytics.duckdb")
    bootstrap_demo: bool = True
    host: str = "127.0.0.1"
    port: int = 3102
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    llm_timeout_seconds: float = 30.0
    embedding_base_url: str | None = None
    embedding_model: str = "baai/bge-m3"
    embedding_revision: str = "openrouter-baai-bge-m3"
    embedding_dimension: int = 1024
    embedding_timeout_seconds: float = 8.0
    embedding_batch_size: int = 32
    embedding_max_concurrency: int = 3
    auth_secret: str = "bi-agent-development-secret-change-me"
    platform_secret: str | None = None
    auth_token_ttl_seconds: int = 8 * 60 * 60
    require_auth: bool = False
    demo_password: str = "bi-agent-demo"
    web_origins: tuple[str, ...] = (
        "http://localhost:3101",
        "http://127.0.0.1:3101",
    )
    analytics_backend: str = "duckdb"
    postgres_dsn: str | None = None
    clickhouse_dsn: str | None = None
    analytics_query_timeout_seconds: float = 30.0
    analytics_connect_timeout_seconds: float = 10.0

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            control_database_url=os.getenv(
                "BI_CONTROL_DATABASE_URL", "sqlite:///./var/control.db"
            ),
            analytics_backend=os.getenv("BI_ANALYTICS_BACKEND", "duckdb")
            .strip()
            .lower(),
            duckdb_path=Path(os.getenv("BI_DUCKDB_PATH", "./var/analytics.duckdb")),
            postgres_dsn=os.getenv("BI_POSTGRES_DSN"),
            clickhouse_dsn=os.getenv("BI_CLICKHOUSE_DSN"),
            analytics_query_timeout_seconds=float(
                os.getenv("BI_ANALYTICS_QUERY_TIMEOUT_SECONDS", "30")
            ),
            analytics_connect_timeout_seconds=float(
                os.getenv("BI_ANALYTICS_CONNECT_TIMEOUT_SECONDS", "10")
            ),
            bootstrap_demo=os.getenv("BI_BOOTSTRAP_DEMO", "true").lower()
            in {"1", "true", "yes"},
            host=os.getenv("BI_API_HOST", "127.0.0.1"),
            port=int(os.getenv("BI_API_PORT", "3102")),
            llm_base_url=os.getenv("BI_LLM_BASE_URL"),
            llm_api_key=os.getenv("BI_LLM_API_KEY"),
            llm_model=os.getenv("BI_LLM_MODEL"),
            llm_timeout_seconds=float(os.getenv("BI_LLM_TIMEOUT_SECONDS", "30")),
            embedding_base_url=os.getenv("BI_EMBEDDING_BASE_URL"),
            embedding_model=os.getenv("BI_EMBEDDING_MODEL", "baai/bge-m3"),
            embedding_revision=os.getenv(
                "BI_EMBEDDING_REVISION",
                "openrouter-baai-bge-m3",
            ),
            embedding_dimension=int(os.getenv("BI_EMBEDDING_DIMENSION", "1024")),
            embedding_timeout_seconds=float(
                os.getenv("BI_EMBEDDING_TIMEOUT_SECONDS", "8")
            ),
            embedding_batch_size=int(os.getenv("BI_EMBEDDING_BATCH_SIZE", "32")),
            embedding_max_concurrency=int(
                os.getenv("BI_EMBEDDING_MAX_CONCURRENCY", "3")
            ),
            auth_secret=os.getenv(
                "BI_AUTH_SECRET",
                "bi-agent-development-secret-change-me",
            ),
            platform_secret=os.getenv("BI_PLATFORM_SECRET"),
            auth_token_ttl_seconds=int(
                os.getenv("BI_AUTH_TOKEN_TTL_SECONDS", str(8 * 60 * 60))
            ),
            require_auth=os.getenv("BI_REQUIRE_AUTH", "false").lower()
            in {"1", "true", "yes"},
            demo_password=os.getenv("BI_DEMO_PASSWORD", "bi-agent-demo"),
            web_origins=tuple(
                item.strip()
                for item in os.getenv(
                    "BI_WEB_ORIGINS",
                    "http://localhost:3101,http://127.0.0.1:3101",
                ).split(",")
                if item.strip()
            ),
        )
