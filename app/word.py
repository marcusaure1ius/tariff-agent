"""Extract visible paragraphs, cells and note references from a bounded Word document."""

import re

from defusedxml import ElementTree

WML = frozenset(
    (
        "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
        "http://purl.oclc.org/ooxml/wordprocessingml/main",
    )
)
PART_LIMIT = 4_000_000
MAX_NODES = 85000


class DocumentBundle(ValueError):
    """A ZIP with multiple documents cannot be treated as a single current book."""

    summary = ""


class LegacyWord(ValueError):
    """Word 97–2003 uses OLE, not the spreadsheet format."""


def name(node):
    domain, _, local = node.tag.rpartition("}")
    return local if domain.lstrip("{") in WML else ""


def attribute(node, key):
    return next(
        (
            node.attrib["{" + uri + "}" + key]
            for uri in WML
            if "{" + uri + "}" + key in node.attrib
        ),
        "",
    )


def parse(z, path):
    info = z.getinfo(path)
    if info.file_size > PART_LIMIT or info.flag_bits & 1:
        raise ValueError("Документ Word слишком большой или защищён паролем")
    with z.open(info) as fp:
        data = fp.read(PART_LIMIT + 1)
    if len(data) > PART_LIMIT or data.count(b"<") > MAX_NODES * 2:
        raise ValueError("Слишком сложная разметка Word")
    root = ElementTree.fromstring(
        data, forbid_dtd=True, forbid_entities=True, forbid_external=True
    )
    if sum(1 for _ in root.iter()) > MAX_NODES:
        raise ValueError("Слишком много элементов Word")
    return root


def visible(node):
    pieces = []
    stack = [node]
    while stack:
        child = stack.pop()
        tag = name(child)
        if tag in {
            "del",
            "moveFrom",
            "instrText",
            "delText",
            "drawing",
            "pict",
            "object",
            "altChunk",
        }:
            continue
        if tag == "r" and any(
            name(prop) in {"vanish", "webHidden"}
            for pr in child
            if name(pr) == "rPr"
            for prop in pr
        ):
            continue
        if tag == "t":
            pieces.append(child.text or "")
        elif tag in {"tab", "br", "cr", "p", "tc"}:
            pieces.append(" ")
        elif tag in {"footnoteReference", "endnoteReference"}:
            pieces.append(" [сноска " + attribute(child, "id") + "] ")
        stack.extend(reversed(child))
    return " ".join("".join(pieces).split())


def read(z):
    if len(z.namelist()) != len(set(z.namelist())) or any(
        p.lower().endswith("vbaproject.bin") for p in z.namelist()
    ):
        raise ValueError("Файл Word содержит макросы или неоднозначные разделы")
    doc = parse(z, "word/document.xml")
    body = next((el for el in doc if name(el) == "body"), None)
    if name(doc) != "document" or body is None:
        raise ValueError("Не найден текст документа Word")
    pages = {}

    def emit(loc, text):
        if len(text) > 60000 or len(pages) >= 8000:
            raise ValueError("Слишком большой документ Word")
        if text:
            pages[loc] = text

    # Preserve original indices including empty rows. A whole table row has one source anchor.
    para = table = 0
    stack = list(reversed(body))
    while stack:
        node = stack.pop()
        tag = name(node)
        if tag == "p":
            para += 1
            emit(f"Абзац {para}", visible(node))
        elif tag == "tbl":
            table += 1
            for number, row in enumerate((r for r in node if name(r) == "tr"), 1):
                cells = [visible(c) for c in row if name(c) == "tc"]
                if any(cells):
                    emit(f"Таблица {table} · строка {number}", " | ".join(cells))
        elif tag in {"sdt", "sdtContent", "ins", "customXml", "moveTo"}:
            stack.extend(reversed(node))
    if not pages:
        raise ValueError("В документе Word нет доступного текста")
    for part, title in (("footnote", "Сноска"), ("endnote", "Концевая сноска")):
        path = "word/" + part + "s.xml"
        if path not in z.namelist():
            continue
        for note in parse(z, path):
            number = attribute(note, "id")
            if (
                name(note) == part
                and re.fullmatch(r"[0-9]{1,9}", number)
                and attribute(note, "type") in ("", "normal")
            ):
                emit(f"{title} {number}", visible(note))
    return pages
