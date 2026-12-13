from pathlib import Path

import pytest
from pydantic import ValidationError

from document_intelligence.config import ENV_FILE, Settings


def test_defaults() -> None:
    assert Settings().log_level == "INFO"


def test_environment_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    assert Settings().log_level == "DEBUG"


def test_invalid_value_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "LOUD")
    with pytest.raises(ValidationError):
        Settings()


def test_env_file_is_loaded_and_unknown_keys_ignored(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("LOG_LEVEL=ERROR\nOPENAI_API_KEY=not-used-yet\n")
    monkeypatch.setitem(Settings.model_config, "env_file", env_file)
    assert Settings().log_level == "ERROR"


def test_env_file_path_is_absolute_repo_root() -> None:
    assert ENV_FILE.is_absolute()
    assert ENV_FILE == Path(__file__).resolve().parents[2] / ".env"
