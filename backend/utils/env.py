from io import StringIO
import os
from pathlib import Path

from dotenv import dotenv_values


def load_project_env(project_root: Path) -> None:
    env_path = project_root / ".env"
    if not env_path.is_file():
        return

    contents = env_path.read_bytes()
    if contents.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = contents.decode("utf-16")
    else:
        text = contents.decode("utf-8-sig")
    for key, value in dotenv_values(stream=StringIO(text)).items():
        if value is not None:
            os.environ.setdefault(key, value)
