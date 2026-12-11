from pathlib import Path

import pytest
from pydantic import ValidationError

from groot.config import Settings


def make(tmp_path: Path, timezone: str, host: str = "127.0.0.1") -> Settings:
    return Settings(data_dir=tmp_path, timezone=timezone, host=host, _env_file=None)


def test_rejects_unknown_timezone(tmp_path: Path) -> None:
    # Arrange
    timezone = "Mars/Olympus"

    # Act & Assert
    with pytest.raises(ValidationError, match="unknown IANA time zone"):
        make(tmp_path, timezone=timezone)


def test_rejects_non_loopback_host(tmp_path: Path) -> None:
    # Arrange
    host = "0.0.0.0"

    # Act & Assert
    with pytest.raises(ValidationError, match="loopback"):
        make(tmp_path, timezone="Asia/Kolkata", host=host)


def test_paths_live_under_data_dir(tmp_path: Path) -> None:
    # Act
    settings = make(tmp_path, timezone="Asia/Kolkata")

    # Assert
    assert settings.db_path.parent == tmp_path
    assert settings.api_token_path.parent == tmp_path
    assert settings.tz.key == "Asia/Kolkata"


def test_client_talks_to_this_machine_by_default(tmp_path: Path) -> None:
    # Act
    settings = make(tmp_path, timezone="Asia/Kolkata")

    # Assert
    assert settings.base_url == "http://127.0.0.1:8765"


def test_remote_service_url_loses_its_trailing_slash(tmp_path: Path) -> None:
    # Arrange
    remote = Settings(
        data_dir=tmp_path,
        timezone="Asia/Kolkata",
        service_url="https://box.tail1234.ts.net/",
        _env_file=None,
    )

    # Act
    base_url = remote.base_url

    # Assert
    assert base_url == "https://box.tail1234.ts.net"


def test_remote_service_must_be_https(tmp_path: Path) -> None:
    # Arrange
    service_url = "http://box.tail1234.ts.net"

    # Act & Assert
    with pytest.raises(ValidationError, match="https"):
        Settings(
            data_dir=tmp_path,
            timezone="Asia/Kolkata",
            service_url=service_url,
            _env_file=None,
        )
