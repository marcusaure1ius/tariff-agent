"""Synthetic ruling lines and built-in Helvetica. No bank data or model weights."""

import json
from contextlib import nullcontext
from types import SimpleNamespace

from qa import wb_cells, wb_rates
from qa.labels import wb_label
from qa.news_pool import digest, save


def pdf(plain=False):
    cells = [
        (20, 188, "Rates from 11.01.2025"),
        (15, 126, "Currency"),
        (95, 126, "Amount"),
        (183, 141, "Term / Annual interest"),
        (335, 126, "Payment"),
        (180, 111, "19 days"),
        (260, 111, "39 days"),
        (15, 81, "RUB"),
        (95, 81, "1000-4000"),
        (180, 81, "2,11%"),
        (260, 81, "2,17%"),
        (335, 81, "Last day"),
        (20, 37, "Other terms by agreement"),
    ]
    rules = [
        *((x, 70, x, 160) for x in (10, 90, 170, 330, 410)),
        *((10, y, 410, y) for y in (70, 100, 160)),
        (250, 100, 250, 130),
        (250, 70, 250, 100),
        (170, 130, 330, 130),
    ]
    stream = "\n".join(
        [f"{a} {b} m {c} {d} l S" for a, b, c, d in rules if not plain]
        + [f"BT /F1 10 Tf {x} {y} Td ({text}) Tj ET" for x, y, text in cells]
    ).encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> /MediaBox [0 0 420 225] /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
    ]
    data = b"%PDF-1.4\n"
    xref = b"xref\n0 6\n0000000000 65535 f \n"
    for index, obj in enumerate(objects, 1):
        xref += b"%010d 00000 n \n" % len(data)
        data += b"%d 0 obj\n" % index + obj + b"\nendobj\n"
    return (
        data
        + xref
        + b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n" % len(data)
        + b"%%EOF\n"
    )


class FakeEngine:
    def __init__(self):
        self.calls = 0
        self.tiles = []

    def SetImage(self, im):
        self.tiles.append(im.copy())

    def Recognize(self, timeout):
        return timeout == 4000

    def MeanTextConf(self):
        return 91

    def GetUTF8Text(self):
        return ("2.11%\n", "2,71%\n")[self.calls % 2]

    def Clear(self):
        self.calls += 1


def package(directory, monkeypatch):
    folder = directory.resolve()
    target = folder / wb_rates.VERSION
    rows = []
    for fmt in (False, True):
        doc = pdf(plain=fmt)
        sha = digest(doc)
        save(folder / "originals" / sha, doc)
        rows.append(dict(series="rates", decision="pending", digest=sha))
    rows.append(dict(series="rates", decision="prior"))
    rows.append(dict(series="other", decision="pending"))
    frame = dict(entries=rows, eligible=False)
    key = "a" * 64

    def load(f, checksum):
        assert f == folder and checksum == key
        return frame

    monkeypatch.setattr(wb_rates.wb_frame, "verify", load)
    monkeypatch.setattr(wb_cells, "engine", lambda _: nullcontext(FakeEngine()))
    ref = wb_rates.freeze(folder, key)
    plan = ref["sha256"]
    assert ref["documents"] == 2 and not ref["eligible"]
    tasks, record = wb_rates.build(folder, plan)
    info = wb_rates.run("package", folder, plan)
    return SimpleNamespace(
        folder=folder,
        target=target,
        rows=rows,
        plan=plan,
        ref=key,
        tasks=tasks,
        record=record,
        info=info,
    )


def vote(folder, questions, model, choice=1):
    rows = wb_label.load_questions(folder, questions)
    dest = wb_label.replies(folder, model)
    ballots = []
    for row in rows.values():
        scores = [int(i == choice) for i, _ in enumerate(wb_label.options(row))]
        ballots.append(wb_label.reply(row, model, questions, scores))
    dest.write_text("".join(json.dumps(b) + "\n" for b in ballots))
    return dest, ballots
