"""Compare two offline labelling methods on synthetic data. Never a release receipt."""

import argparse
import json
import os
from pathlib import Path

if __package__:
    from . import book_label as labels
else:
    import book_label as labels

FIXTURES = Path(__file__).with_name("book_exercises.json")
REVISION = "c3b08ffb61cd97ef527ec32460ba63f122e9fc6e8f739c3db018817c056e7ced"


def exercises():
    raw = labels.content(FIXTURES)
    if labels.sha(raw) != REVISION:
        raise ValueError("Изменились учебные примеры")
    corpus = json.loads(raw, object_pairs_hook=labels.unique)
    seen = set()
    rows, truth = {}, {}
    for stage, size in (("teach", 4), ("check", 8)):
        for kind, choices in labels.CHOICES.items():
            groups = corpus[stage][kind]
            if len(groups) != len(choices):
                raise ValueError("Пропущена группа примеров")
            for answer, phrases in enumerate(groups):
                if len(phrases) != size:
                    raise ValueError("Неполная группа примеров")
                for text in phrases:
                    left, mark, right = text.split("|")
                    row = dict(kind=kind, left=left, mark=mark, right=right)
                    key = labels.identity(row)
                    if key in seen:
                        raise ValueError("Повтор учебного примера")
                    seen.add(key)
                    if stage == "check":
                        rows[key] = row
                        truth[key] = answer
    return rows, truth


def prepare(folder, rows):
    if folder.absolute() != folder.resolve():
        raise ValueError("Проверьте путь к учебной выборке")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "questions.json"
    data = labels.encoded({"protocol": labels.PROTOCOL, "questions": rows})
    expected = labels.sha(data)
    if not path.exists():
        with path.open("xb") as out:
            out.write(data)
    labels.load_questions(folder, expected)
    return expected


def report(rows, truth, answers):
    ids = set(rows)
    if (
        not ids
        or ids != set(truth)
        or set(answers) != set(labels.MODELS)
        or any(set(batch) != ids for batch in answers.values())
    ):
        raise ValueError("Для сравнения нужны все примеры и результаты двух моделей")
    results = {}
    for topic in labels.QUESTIONS:
        keys = [key for key, row in rows.items() if row["kind"] == topic]
        correct = wrong = 0
        for key in keys:
            votes = [batch[key] for batch in answers.values()]
            if any(
                v is not None
                and (type(v) is not int or not 0 <= v < len(labels.CHOICES[topic]))
                for v in votes
            ):
                raise ValueError("Недопустимый ответ модели")
            if len(set(votes)) != 1 or votes[0] is None:
                continue
            if truth[key] == votes[0]:
                correct += 1
            else:
                wrong += 1
        results[topic] = dict(
            total=len(keys),
            correct=correct,
            wrong=wrong,
            disputed=len(keys) - correct - wrong,
        )
    return results


def compare(folder):
    rows, truth = exercises()
    ref = prepare(folder, rows)
    results = {}
    for words in (False, True):
        answers = {
            model: labels.validated(
                folder, ref, dict(sorted(rows.items())), model, words=words
            )
            for model in labels.MODELS
        }
        results["words" if words else "digits"] = report(rows, truth, answers)
    return dict(
        eligible=False,
        synthetic=True,
        examples=REVISION,
        questions=ref,
        confidence=labels.CONFIDENCE,
        results=results,
    )


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--model", choices=list(labels.MODELS))
    args = parser.parse_args()
    if args.model:
        rows, _ = exercises()
        ref = prepare(args.folder, rows)
        for words in (False, True):
            labels.run(args.folder, ref, args.model, words=words)
    else:
        print(json.dumps(compare(args.folder), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
