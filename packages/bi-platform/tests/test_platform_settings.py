from pathlib import Path

from bi_contracts import LlmSettingsUpdateRequest
from bi_platform import PlatformSettingsService
from sqlalchemy import create_engine, text


def test_llm_secret_is_encrypted_and_can_be_rotated(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'control.db'}")
    service = PlatformSettingsService(engine, secret="test-secret-that-is-long-enough")

    saved = service.update_llm(
        "default",
        LlmSettingsUpdateRequest(
            endpoint="https://llm.example.com/v1",
            model="planner",
            api_key="secret-key-1234",
        ),
        updated_by="admin@example.com",
    )

    assert saved.api_key_configured is True
    assert saved.api_key_hint == "1234"
    with engine.connect() as connection:
        stored = connection.execute(
            text("SELECT api_key_cipher FROM llm_settings WHERE tenant_id = 'default'")
        ).scalar_one()
    assert "secret-key-1234" not in stored
    llm_connection = service.get_llm_connection("default")
    assert llm_connection is not None
    assert llm_connection.api_key == "secret-key-1234"

    preserved = service.update_llm(
        "default",
        LlmSettingsUpdateRequest(timeout_seconds=60),
        updated_by="admin@example.com",
    )
    assert preserved.api_key_configured is True
    preserved_connection = service.get_llm_connection("default")
    assert preserved_connection is not None
    assert preserved_connection.api_key == "secret-key-1234"

    cleared = service.update_llm(
        "default",
        LlmSettingsUpdateRequest(clear_api_key=True),
        updated_by="admin@example.com",
    )
    assert cleared.api_key_configured is False
    cleared_connection = service.get_llm_connection("default")
    assert cleared_connection is not None
    assert cleared_connection.api_key is None
