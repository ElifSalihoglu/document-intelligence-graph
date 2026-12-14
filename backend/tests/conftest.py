import pytest

from document_intelligence.config import Settings

SETTING_ENV_VARS = (
    "LOG_LEVEL",
    "NEO4J_URI",
    "NEO4J_USER",
    "NEO4J_PASSWORD",
    "NEO4J_TIMEOUT_SECONDS",
    "STORAGE_DIR",
    "MAX_UPLOAD_BYTES",
    "OPENAI_API_KEY",
    "OPENAI_MODEL",
    "OPENAI_TIMEOUT_SECONDS",
    "OPENAI_MAX_OUTPUT_TOKENS",
    "OPENAI_MAX_RETRIES",
    "OPENAI_TOTAL_TIMEOUT_SECONDS",
    "EXTRACTION_MAX_CONCURRENCY",
    "EXTRACTION_MAX_ATTEMPTS",
    "ISOLATE_PDF_PARSING",
    "PDF_PARSE_TIMEOUT_SECONDS",
)


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests independent of the developer's shell environment and local .env."""
    for name in SETTING_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    # Spawning a parsing process costs about a second; tests that need it turn it on.
    monkeypatch.setenv("ISOLATE_PDF_PARSING", "false")
