"""Versioned boundary between collection and processing. No network or DB calls."""

import hashlib
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from .browser import valid_url
from .documents import MAX_BYTES

Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


def identity(*parts: str) -> str:
    """Delimiter and length independent, stable across restarts."""
    seed = hashlib.sha256()
    for part in parts:
        data = part.encode("utf-8")
        seed.update(len(data).to_bytes(8, "big"))
        seed.update(data)
    return seed.hexdigest()


class Record(BaseModel):
    # Producers may append fields. New meanings need a new major version.
    model_config = ConfigDict(extra="ignore", frozen=True)


class Request(Record):
    schema_version: Literal[1]
    job: str = Field(min_length=1, max_length=128)
    source: str = Field(min_length=1, max_length=200)
    requested_at: AwareDatetime
    sources: list[dict[str, Any]] = Field(default_factory=list)
    pending: list[tuple[str, str, str]] = Field(default_factory=list)
    known_urls: list[str] = Field(default_factory=list)
    known_rss: dict[Digest, Digest] = Field(default_factory=dict)
    regional_links: dict[str, list[dict[str, str]]] = Field(default_factory=dict)

    @property
    def id(self):
        return identity("capture.v1", self.job, self.source)

    def context(self):
        return {
            "sources": self.sources,
            "checks": {
                self.source: {
                    "pending": self.pending,
                    "regionalLinks": self.regional_links,
                }
            },
        }


class Material(Record):
    url: str = Field(max_length=4096)
    title: str = Field(max_length=500)
    digest: Digest
    size: int = Field(gt=0, le=MAX_BYTES)
    observed_at: AwareDatetime
    effective_from: date | None = None
    region: str = ""
    segment: str = ""

    @field_validator("url")
    @classmethod
    def public_https(cls, value):
        if not valid_url(value):
            raise ValueError("Ожидается открытый HTTPS-адрес без реквизитов доступа")
        return value

    def revision(self, source):
        return identity(
            "revision.v1", source, self.url, self.region, self.segment, self.digest
        )

    def verify(self, blob):
        if len(blob) != self.size or hashlib.sha256(blob).hexdigest() != self.digest:
            raise ValueError("Содержимое файла отличается от сохранённой редакции")
        return blob


class Check(Record):
    schema_version: Literal[1]
    request_id: Digest
    source: str = Field(min_length=1, max_length=200)
    started_at: AwareDatetime
    finished_at: AwareDatetime
    materials: list[Material] = Field(default_factory=list)
    report: dict[str, Any]
    catalog: dict[str, Any] | None = None

    @model_validator(mode="after")
    def invariants(self):
        if self.finished_at < self.started_at:
            raise ValueError("Проверка закончилась раньше начала")
        for item in self.materials:
            if not self.started_at <= item.observed_at <= self.finished_at:
                raise ValueError("Дата получения вне проверки")
        if not isinstance(self.report.get("count"), int) or self.report["count"] < 0:
            raise ValueError("Нет результата сбора")
        for key in ("logs", "failed"):
            if not isinstance(self.report.get(key), list):
                raise ValueError("Нет журнала проверки")
        return self

    def matches(self, request):
        if self.source != request.source or self.request_id != request.id:
            raise ValueError("Результат от другого задания")
        return self

    def unique(self):
        seen = set()
        for item in self.materials:
            key = item.revision(self.source)
            if key not in seen:
                seen.add(key)
                yield item
