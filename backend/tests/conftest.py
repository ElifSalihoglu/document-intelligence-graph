import pytest

from document_intelligence.config import Settings


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests independent of the developer's shell environment and local .env."""
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    monkeypatch.setitem(Settings.model_config, "env_file", None)
