from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolved from this file so loading does not depend on the launch directory.
# Layout: <repo>/backend/src/document_intelligence/config.py
ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",  # .env also holds settings for features not built yet
    )

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    neo4j_uri: Annotated[str, Field(pattern=r"^(bolt|neo4j)(\+s|\+ssc)?://.+")] = (
        "bolt://localhost:7687"
    )
    neo4j_user: str = "neo4j"
    # Optional so the app (and /health) starts without credentials; /ready reports 503.
    neo4j_password: SecretStr | None = None
    # Bounds both the driver's connection attempts and each /ready check.
    neo4j_timeout_seconds: Annotated[float, Field(gt=0, le=60)] = 3.0

    # Uploaded PDFs are stored here (a Docker volume in Compose); metadata lives in Neo4j.
    storage_dir: Path = ENV_FILE.parent / "data" / "uploads"
    max_upload_bytes: Annotated[int, Field(gt=0)] = 20 * 1024 * 1024
    # Untrusted PDFs are parsed (upload validation, guardrails) in a child process that is
    # killed after the timeout. Turn isolation off only where processes cannot be spawned.
    isolate_pdf_parsing: bool = True
    pdf_parse_timeout_seconds: Annotated[float, Field(gt=0, le=120)] = 10.0

    # Document extraction. Not configured by default: no key or no model means no extractor.
    openai_api_key: SecretStr | None = None
    openai_model: str | None = None  # must support PDF input and Structured Outputs
    openai_timeout_seconds: Annotated[float, Field(gt=0, le=600)] = 120.0
    openai_max_output_tokens: Annotated[int, Field(gt=0)] = 8000
    # The SDK retries timeouts, connection errors, 408/409/429 and 5xx; the total deadline
    # bounds one extraction including every attempt and the waits between them.
    openai_max_retries: Annotated[int, Field(ge=0, le=5)] = 2
    openai_total_timeout_seconds: Annotated[float, Field(gt=0, le=1800)] = 300.0

    # Extraction runs (see extraction_service.py). Runs beyond the limit are refused, not queued.
    extraction_max_concurrency: Annotated[int, Field(ge=1, le=16)] = 2
    # Automatic retries of a failed or stale run; ``?force=true`` goes beyond it.
    extraction_max_attempts: Annotated[int, Field(ge=1, le=10)] = 3
