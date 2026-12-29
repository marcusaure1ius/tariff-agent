import os
import re
from pathlib import Path


def read_env():
    path = Path(".env")
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        key, _, value = line.partition("=")
        if re.fullmatch("[A-Z_][A-Z_0-9]*", key.strip()):
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def key():
    return os.getenv("POLZA_API_KEY") or os.getenv("POLZA_AI_API_KEY")


BASE = "https://polza.ai/api/v1"
MINI = "openai/gpt-5.4-mini"
PRO = "openai/gpt-5.4"
JEV = "typesafe/jev"
FLASH = "deepseek/deepseek-v4.1-flash-1017"


def init():
    read_env()
    if (
        not os.getenv("DATABASE_URL")
        and Path(".env.db").exists()
        and os.getenv("RADAR_LOCAL_DB") == "1"
    ):
        password = Path(".env.db").read_text().strip().split("=", 1)[1]
        os.environ["DATABASE_URL"] = (
            f"postgresql://radar:{password}@127.0.0.1:55439/radar"
        )
