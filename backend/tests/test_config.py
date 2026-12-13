from pathlib import Path

import pytest
from pydantic import ValidationError

from document_intelligence.config import ENV_FILE, Settings


def test_defaults() -> None:
    settings = Settings()
    assert settings.log_level == "INFO"
    assert settings.neo4j_uri == "bolt://localhost:7687"
    assert settings.neo4j_user == "neo4j"
    assert settings.neo4j_password is None
    assert settings.neo4j_timeout_seconds == 3.0


def test_environment_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("NEO4J_URI", "neo4j://db.internal:7687")
    monkeypatch.setenv("NEO4J_USER", "reader")
    monkeypatch.setenv("NEO4J_PASSWORD", "s3cret-value")
    monkeypatch.setenv("NEO4J_TIMEOUT_SECONDS", "1.5")

    settings = Settings()

    assert settings.log_level == "DEBUG"
    assert settings.neo4j_uri == "neo4j://db.internal:7687"
    assert settings.neo4j_user == "reader"
    assert settings.neo4j_password is not None
    assert settings.neo4j_password.get_secret_value() == "s3cret-value"
    assert settings.neo4j_timeout_seconds == 1.5


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("LOG_LEVEL", "LOUD"),
        ("NEO4J_URI", "http://localhost:7474"),
        ("NEO4J_URI", "localhost:7687"),
        ("NEO4J_TIMEOUT_SECONDS", "0"),
        ("NEO4J_TIMEOUT_SECONDS", "-1"),
        ("NEO4J_TIMEOUT_SECONDS", "soon"),
    ],
)
def test_invalid_value_is_rejected(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings()


def test_password_is_not_exposed_in_repr_or_validation_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NEO4J_PASSWORD", "s3cret-value")
    assert "s3cret-value" not in repr(Settings())
    assert "s3cret-value" not in Settings().model_dump_json()

    monkeypatch.setenv("LOG_LEVEL", "LOUD")
    with pytest.raises(ValidationError) as error:
        Settings()
    assert "s3cret-value" not in str(error.value)


def test_env_file_is_loaded_and_unknown_keys_ignored(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("LOG_LEVEL=ERROR\nNEO4J_USER=from-file\nOPENAI_API_KEY=not-used-yet\n")
    monkeypatch.setitem(Settings.model_config, "env_file", env_file)
    settings = Settings()
    assert settings.log_level == "ERROR"
    assert settings.neo4j_user == "from-file"


def test_env_file_path_is_absolute_repo_root() -> None:
    assert ENV_FILE.is_absolute()
    assert ENV_FILE == Path(__file__).resolve().parents[2] / ".env"
