"""Generate unique, local-only credentials. Never prints secret values."""

import argparse
import os
import secrets
from pathlib import Path


def add_speech(config):
    import stat

    name = "TEST_ASR_TOKEN"
    flags = os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW
    with os.fdopen(os.open(config, flags), "r+") as file:
        info = os.fstat(file.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_nlink != 1
            or info.st_uid != os.geteuid()
        ):
            raise SystemExit("Ожидается защищённый файл владельца с правами 600")
        if config.name != ".env.test":
            raise SystemExit("Поддерживается только профиль тестового контура")
        headers = {line.partition("=")[0].strip() for line in file}
        if not {"TEST_AGENT_TOKEN", "TEST_DB_PASSWORD"} <= headers:
            raise SystemExit("Проверьте профиль тестового контура")
        if name in headers:
            return False
        file.write(f"\n{name}='{secrets.token_hex(32)}'\n")
        file.flush()
        os.fsync(file.fileno())
    return True


def generate(folder):
    import bcrypt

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
        "TEST_ASR_TOKEN": secrets.token_hex(32),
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
    parser.add_argument("--add-speech", type=Path, metavar="FILE")
    args = parser.parse_args()
    if args.add_speech:
        print("Ключ добавлен" if add_speech(args.add_speech) else "Ключ уже есть")
    else:
        generate(Path(".local") / ("test-" + args.profile))
