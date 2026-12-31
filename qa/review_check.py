"""Render an offline completeness check, without copying any evidence or answers."""

import base64
import hashlib
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent
MARK = "<!-- radar-local-review-check-v1 -->"


def fingerprint(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def manifest_item(kind, title, data, fields):
    key = data["key"]
    groups = []
    for name in fields:
        rows = data[name]
        group = dict(
            name=name,
            codes=[fingerprint(key + "\0" + row["id"]) for row in rows],
        )
        if name == "clauses":
            choices = data.get("choices", {})
            if not isinstance(choices, dict):
                raise ValueError("Неизвестные варианты решений")
            options = []
            for row in rows:
                topic = row.get("kind", "")
                if not isinstance(topic, str) or not isinstance(
                    choices.get(topic, []), list
                ):
                    raise ValueError("Неизвестная тема решения")
                options.append(len(choices.get(topic, [])))
            group["options"] = options
        groups.append(group)
    return dict(kind=kind, title=title, signature=fingerprint(key), groups=groups)


def render(manifest):
    body = (BASE / "review_check.js").read_text(encoding="utf-8")
    if "</script" in body.lower():
        raise ValueError("Разметка в коде проверки")
    digest = hashlib.sha256(body.encode("utf-8")).digest()
    payload = json.dumps(manifest, ensure_ascii=True, separators=(",", ":"))
    return (
        (BASE / "review_check.html")
        .read_text(encoding="utf-8")
        .replace("{{HASH}}", base64.b64encode(digest).decode())
        .replace("{{SCRIPT}}", body)
        .replace("{{MANIFEST}}", payload.replace("<", r"\u003c"))
    )
