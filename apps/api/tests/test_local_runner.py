from pathlib import Path

from bi_agent_api.local import (
    _runtime_environment,
    find_repository_root,
    load_env_file,
)
from pytest import MonkeyPatch


def test_load_env_file_preserves_existing_values(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "BI_API_PORT=9000\nexport BI_REQUIRE_AUTH='false'\n# ignored\n",
        encoding="utf-8",
    )
    target = {"BI_API_PORT": "8001"}

    load_env_file(env_file, target)

    assert target == {
        "BI_API_PORT": "8001",
        "BI_REQUIRE_AUTH": "false",
    }


def test_runtime_environment_defaults_to_local_sqlite_and_duckdb(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    for name in (
        "BI_CONTROL_DATABASE_URL",
        "BI_DUCKDB_PATH",
        "BI_REQUIRE_AUTH",
        "NEXT_PUBLIC_API_BASE_URL",
        "BI_API_PORT",
        "BI_WEB_PORT",
        "BI_WEB_ORIGINS",
    ):
        monkeypatch.delenv(name, raising=False)

    env = _runtime_environment(tmp_path)

    assert env["BI_CONTROL_DATABASE_URL"] == (
        f"sqlite:///{tmp_path / 'var' / 'control.db'}"
    )
    assert env["BI_DUCKDB_PATH"] == str(tmp_path / "var" / "analytics.duckdb")
    assert env["BI_REQUIRE_AUTH"] == "true"
    assert env["BI_WEB_ORIGINS"] == ("http://127.0.0.1:3101,http://localhost:3101")
    assert env["NEXT_PUBLIC_API_BASE_URL"] == "http://127.0.0.1:3102"


def test_repository_root_contains_web_workspace(tmp_path: Path) -> None:
    (tmp_path / "apps" / "web").mkdir(parents=True)
    (tmp_path / "apps" / "web" / "package.json").write_text("{}", encoding="utf-8")
    nested = tmp_path / "apps" / "api"
    nested.mkdir(parents=True)

    assert find_repository_root(nested) == tmp_path
