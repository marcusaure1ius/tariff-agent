"""Build a small fake batch for the offline browser exercise. No external inputs."""

import json
import re
import sys
from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import pypdfium2 as pdfium
import pytest
import wb_fixture

from qa import condition_review as review
from qa import wb_conditions as contract
from qa.labels import condition_label as labels
from qa.news_pool import digest


def two_pages(data):
    result = BytesIO()
    with (
        closing(pdfium.PdfDocument(data)) as src,
        closing(pdfium.PdfDocument.new()) as doc,
    ):
        doc.import_pages(src)
        doc.import_pages(src)
        doc.save(result)
    # PDFium adds a timestamp and a random trailer ID. Keep the two toy
    # pages identical for a separate verifier process.
    return re.sub(
        rb"/ID\[(?:<[A-Fa-f0-9]{32}>){2}\]",
        b"/ID[" + (b"<" + b"0" * 32 + b">") * 2 + b"]",
        re.sub(rb"(?<=CreationDate\(D:)\d{14}", b"20220101000000", result.getvalue()),
    )


def setup(folder, patch):
    originals = folder / "originals"
    originals.mkdir()
    content = (two_pages(wb_fixture.pdf()), wb_fixture.pdf(True))
    entries = []
    for n, raw in enumerate(content):
        key = digest(raw)
        (originals / key).write_bytes(raw)
        entries.append(dict(order=n, series="classic", decision="pending", digest=key))
    frame = dict(
        entries=entries,
        candidatePairs=[dict(series="classic", before=0, after=1)],
        eligible=False,
    )
    patch.setattr(contract.wb_frame, "verify", lambda path, expected: frame)

    def texts(data):
        # A mock Russian text layer on top of two different toy page layouts.
        if data == content[0]:
            yield "Пример </script> для проверки"
        yield "Пополнение депозита Не предусмотрено </script><script>throw 7</script>"

    patch.setattr(review.book_passages, "pages", texts)
    key = contract.run("freeze", folder, "d" * 64)["sha256"]
    report = contract.run("package", folder, key)
    target = folder / contract.VERSION
    expected = report["questions"]
    rows = labels.packet.load(target, expected)
    for model in labels.base.MODELS:
        replies = []
        for row in rows.values():
            result = labels.packet.reply(row, expected, model, [0, 1, 0, 0])
            replies.append(json.dumps(result) + "\n")
        labels.packet.path(target, model).write_text("".join(replies))
    return key


def example(folder, patch):
    key = setup(folder, patch)
    return review.assemble(folder, key)


if __name__ == "__main__":
    with TemporaryDirectory() as directory, pytest.MonkeyPatch.context() as patch:
        packet, mapping, votes = example(Path(directory).resolve(), patch)
        if sys.argv[1:] == ["render"]:
            sys.stdout.buffer.write(review.render(packet))
        elif sys.argv[1:] == ["check"]:
            print(
                json.dumps(review.check(packet, json.load(sys.stdin), mapping, votes))
            )
        else:
            raise ValueError("Укажите режим")
