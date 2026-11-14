import os
from pathlib import Path

import pytest

from utils.env import load_project_env


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_load_project_env_supports_common_windows_encodings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, encoding: str
) -> None:
    env_name = f"COMMIO_ENV_ENCODING_{encoding.replace('-', '_')}"
    monkeypatch.delenv(env_name, raising=False)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    (tmp_path / ".env").write_text(f"{env_name}=loaded\n", encoding=encoding)

    load_project_env(tmp_path)

    assert os.environ[env_name] == "loaded"


def test_load_project_env_does_not_search_parent_directories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_name = "COMMIO_ENV_PARENT_MUST_NOT_LOAD"
    monkeypatch.delenv(env_name, raising=False)
    (tmp_path / ".env").write_text(f"{env_name}=parent\n", encoding="utf-16")
    project = tmp_path / "project"
    project.mkdir()

    load_project_env(project)

    assert env_name not in os.environ
