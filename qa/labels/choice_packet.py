"""Score blinded closed-choice text packets with the two pinned local models.

Only the rows and their checksums reach the scorer. It never loads application
code, a document registry or remote model code.
"""

import json
import os
from pathlib import Path

if __package__:
    from . import book_label as base
else:
    import book_label as base


def require(ok):
    if not ok:
        raise ValueError("Проверьте комплект вопросов и ответов")


class Packet:
    def __init__(self, protocol, choices, render, max_chars=640):
        self.protocol = protocol
        self.choices = choices
        self.render = render
        self.max_chars = max_chars

    def identity(self, row):
        require(type(row) is dict and set(row) == {"kind", "text"})
        kind, text = row["kind"], row["text"]
        require(type(kind) is str and kind in self.choices)
        require(
            type(text) is str
            and 0 < len(text) <= self.max_chars
            and text == " ".join(text.split())
            and all(c.isprintable() for c in text)
        )
        return base.sha(base.encoded([self.protocol, row]))

    def load(self, folder, expected):
        require(folder.absolute() == folder.resolve() and folder.is_dir())
        raw = base.content(folder / "questions.json")
        require(base.sha(raw) == expected)
        batch = json.loads(raw, object_pairs_hook=base.unique)
        require(
            type(batch) is dict
            and set(batch) == {"questions", "protocol"}
            and batch["protocol"] == self.protocol
        )
        rows = batch["questions"]
        require(type(rows) is dict and 0 < len(rows) <= base.MAX_ITEMS)
        require(all(self.identity(v) == k for k, v in rows.items()))
        return dict(sorted(rows.items()))

    def reply(self, row, expected, model, scores):
        key = self.identity(row)
        options = list(self.choices[row["kind"]])
        require(
            model in base.MODELS
            and type(scores) is list
            and len(scores) == len(options)
        )
        require(all(type(x) in (int, float) and 0 <= x <= 1 for x in scores))
        require(abs(sum(scores) - 1) <= 0.001)
        winner = scores.index(max(scores))
        answer = winner if max(scores) >= base.CONFIDENCE else None
        return dict(
            protocol=self.protocol,
            questions=expected,
            id=key,
            prompt=base.sha(self.render(row, model).encode()),
            model=model,
            revision=base.MODELS[model],
            weights=base.WEIGHTS[model],
            options=options,
            scores=scores,
            answer=answer,
        )

    def path(self, folder, model):
        require(model in base.MODELS and folder.absolute() == folder.resolve())
        return folder / (model + ".choices.jsonl")

    def validated(self, folder, expected, questions, model, *, partial=False):
        path = self.path(folder, model)
        require(self.load(folder, expected) == questions)
        if partial and not path.is_symlink() and not path.exists():
            return {}
        raw = base.content(path)
        lines = raw.splitlines()
        keys = sorted(questions)
        require(raw.endswith(b"\n") and len(lines) <= len(keys))
        require(partial or len(lines) == len(keys))
        result = {}
        for key, line in zip(keys, lines):
            item = json.loads(line, object_pairs_hook=base.unique)
            require(type(item) is dict)
            record = self.reply(questions[key], expected, model, item.get("scores"))
            require(base.encoded(item) == base.encoded(record))
            result[key] = record["answer"]
        return result

    def run(self, folder, expected, model):
        os.umask(0o077)
        folder = Path(folder)
        questions = self.load(folder, expected)
        previous = self.validated(folder, expected, questions, model, partial=True)
        if len(previous) == len(questions):
            print(model, len(previous), "complete")
            return
        weights = base.check_files(model)
        base.require_space(folder, starting=True)
        os.environ.update(
            HF_HUB_OFFLINE="1",
            TRANSFORMERS_OFFLINE="1",
            HF_HUB_DISABLE_TELEMETRY="1",
            HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
            TOKENIZERS_PARALLELISM="false",
        )
        import mlx.core as mx
        from mlx_lm import load

        base.bound_cache(mx)
        engine, tok = load(str(weights), tokenizer_config={"trust_remote_code": False})
        fd = os.open(
            self.path(folder, model),
            os.O_WRONLY | os.O_NOFOLLOW | os.O_APPEND | os.O_CREAT,
            0o600,
        )
        with os.fdopen(fd, "a", encoding="utf-8") as out:
            for index, (key, row) in enumerate(questions.items(), 1):
                if key in previous:
                    continue
                base.require_space(folder)
                scores = base.option_scores(
                    engine,
                    tok,
                    self.render(row, model),
                    self.choices[row["kind"]],
                    chat=False,
                    max_tokens=2048,
                )
                result = self.reply(row, expected, model, scores)
                print(json.dumps(result, allow_nan=False), file=out, flush=True)
                if index % 20 == 0 or index == len(questions):
                    print(model, index, "/", len(questions), flush=True)
        self.validated(folder, expected, questions, model)
