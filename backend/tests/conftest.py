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
)


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests independent of the developer's shell environment and local .env."""
    for name in SETTING_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(Settings.model_config, "env_file", None)
