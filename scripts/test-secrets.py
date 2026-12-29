"""Generate unique, local-only credentials. Never prints secret values."""

import argparse
import os
import secrets
from pathlib import Path

import bcrypt


def generate(folder):
    folder = Path(folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    config = folder / ".env.test"
    credentials = folder / "access.txt"
    if config.exists() or credentials.exists():
        raise SystemExit("Уже существуют настройки. Перезапись отключена.")
    password = secrets.token_urlsafe(27)
    values = {
        "TEST_DB_PASSWORD": secrets.token_hex(32),
        "TEST_CAPTURE_PASSWORD": secrets.token_hex(32),
        "TEST_AGENT_DB_PASSWORD": secrets.token_hex(32),
        "TEST_VAULT_KEY": secrets.token_urlsafe(32) + "=",
        "TEST_AGENT_TOKEN": secrets.token_hex(32),
        "TEST_LOGIN_HASH": bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode(),
    }
    for path, content in (
        (config, "".join(f"{k}='{v}'\n" for k, v in values.items())),
        (credentials, "radar\n" + password + "\n"),
    ):
        with os.fdopen(
            os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), "w"
        ) as f:
            f.write(content)
    print("Созданы отдельные настройки теста. Пароль доступен локально в", credentials)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", choices=("local", "stage"))
    generate(Path(".local") / ("test-" + parser.parse_args().profile))
