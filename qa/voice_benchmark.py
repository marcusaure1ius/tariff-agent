"""Compare Russian vocabulary with the same synthetic clips. Never log audio or text."""

import argparse
import json
import re
import subprocess
import threading
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from asr.decoder import HINTS, MAX_BYTES, MIN_BYTES, Decoder

FOLDER = Path(".local/asr-qa")
CASES = json.loads(
    Path(__file__).with_name("voice_phrases.json").read_text(encoding="utf-8")
)
STAGE = "https://radar-test.aimolniya.ru"
CHECKS = {
    "время": r"\b0?9(?::30| часов 30 минут)\b",
    "50 млн": r"\b50 (?:млн|миллионов)\b",
    "10 млн": r"\b10 (?:млн|миллионов)\b",
    "3 млн": r"\b3 (?:млн|миллиона)\b",
    "30 дней": r"\b30 дней\b",
    "0,2%": r"(?<![\d,.])0[,.]2\s*%",
    "2%": r"(?<![\d,.])2\s*%",
    "10,5%": r"(?<![\d,.])10[,.]5\s*%",
    "Альфа": r"\bальф[ауые]",
    "ВТБ": r"\bвтб\b",
    "Сбер": r"\bсбер",
    "Т-Банк": r"\bт[- ]?банк",
    "Точка": r"\bточк[аеуи]",
    "РКО": r"\bр\s*к\s*о\b",
    "овернайт": r"\bовернайт",
    "депозит": r"\bдепозит",
    "тройка": r"\bтройк",
}
GROUPS = {
    "dictation": ["депозит", "Сбер", "ВТБ", "10 млн", "30 дней"],
    "rank": ["время", "50 млн", "Альфа", "тройка", "овернайт"],
    "banks": ["овернайт", "Альфа", "ВТБ", "Т-Банк", "Точка", "10 млн"],
    "low": ["РКО", "Альфа", "Сбер", "0,2%"],
    "high": ["РКО", "Альфа", "Сбер", "2%"],
    "rate": ["депозит", "Сбер", "3 млн", "10,5%"],
    "restate": ["РКО", "Альфа", "ВТБ"],
}
GROUPS["repeat"] = GROUPS["exact"] = GROUPS["rank"]


def inspect_text(key, text):
    fields = GROUPS[key]
    missing = [field for field in fields if not re.search(CHECKS[field], text, re.I)]
    return dict(matched=len(fields) - len(missing), total=len(fields), missing=missing)


def samples(key):
    path = FOLDER / (key + ".wav")
    with wave.open(str(path)) as f:
        if (f.getnchannels(), f.getsampwidth(), f.getframerate()) != (1, 2, 16000):
            raise ValueError("Expected mono int16 PCM at 16 kHz")
        data = f.readframes(MAX_BYTES // 2 + 1)
        if not MIN_BYTES <= len(data) <= MAX_BYTES:
            raise ValueError("Unexpected clip duration")
        return data


def synthesize():
    FOLDER.mkdir(parents=True, exist_ok=True)
    for key, phrase in CASES.items():
        aiff = FOLDER / (key + ".aiff")
        wav = FOLDER / (key + ".wav")
        if wav.exists():
            continue
        subprocess.run(
            ["say", "-v", "Milena", "-r", "166", "-o", str(aiff), phrase], check=True
        )
        subprocess.run(
            [
                "afconvert",
                "-f",
                "WAVE",
                "-d",
                "LEI16@16000",
                "-c",
                "1",
                str(aiff),
                str(wav),
            ],
            check=True,
        )


def compare(library, directory):
    for label, context in [("no_hints", ""), ("hints", HINTS)]:
        decoder = Decoder(library, directory, hints=context)
        try:
            reports = {
                key: inspect_text(key, decoder.transcribe(samples(key)))
                for key in CASES
            }
        finally:
            decoder.close()
        print(
            json.dumps(
                dict(
                    mode=label,
                    matched=sum(x["matched"] for x in reports.values()),
                    total=sum(x["total"] for x in reports.values()),
                    results=reports,
                ),
                ensure_ascii=False,
            ),
            flush=True,
        )


def stage(commit, parallel, disabled=False):
    if not re.fullmatch("[0-9a-f]{12,40}", commit):
        raise ValueError("Supply a test build SHA")
    with httpx.Client(
        base_url=STAGE, headers={"x-tariff": "local"}, timeout=130, trust_env=False
    ) as client:
        build = client.get("/api/build").raise_for_status().json()
        if build.get("test") is not True or build.get("commit") != commit[:12]:
            raise ValueError("Unexpected test build")
        username, password = (
            Path(".local/test-stage/access.txt").read_text().splitlines()[:2]
        )
        client.post(
            "/api/login", json=dict(username=username, password=password)
        ).raise_for_status()
        try:
            keys = (
                ["dictation"]
                if disabled
                else list(CASES)
                if parallel == 1
                else ["dictation", "low", "high"]
            )
            gate = threading.Barrier(parallel, timeout=10)

            def submit(key):
                audio = samples(key)
                gate.wait()
                begin = time.perf_counter()
                response = client.post(
                    "/api/audio/transcriptions",
                    content=audio,
                    headers={"Content-Type": "application/octet-stream"},
                )
                elapsed = round(time.perf_counter() - begin, 3)
                result = dict(
                    key=key,
                    status=response.status_code,
                    seconds=round(len(audio) / 32000, 2),
                    firstAndFinal=elapsed,
                )
                if response.status_code == 200:
                    result.update(inspect_text(key, response.json()["text"]))
                return result

            with ThreadPoolExecutor(parallel) as pool:
                results = list(pool.map(submit, keys))
            print(
                json.dumps(
                    dict(build=build["commit"], parallel=parallel, results=results),
                    ensure_ascii=False,
                ),
                flush=True,
            )
            if not all(r["status"] == (503 if disabled else 200) for r in results):
                raise SystemExit("Unexpected speech service response")
            if any(
                r["key"] in ("low", "high", "rate")
                and any("%" in s for s in r["missing"])
                for r in results
            ):
                raise SystemExit("A decimal interest rate was lost")
        finally:
            client.post("/api/logout")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument("--generate", action="store_true")
    options.add_argument("--compare", nargs=2, metavar=("LIBRARY", "MODEL_DIR"))
    options.add_argument("--stage", metavar="TEST_BUILD")
    parser.add_argument("--parallel", type=int, choices=(1, 3), default=1)
    parser.add_argument("--disabled", action="store_true")
    args = parser.parse_args()
    if args.disabled and (not args.stage or args.parallel != 1):
        parser.error("--disabled needs --stage and a single request")
    if args.generate:
        synthesize()
    elif args.compare:
        compare(*args.compare)
    else:
        stage(args.stage, args.parallel, args.disabled)
