"""Optional metadata-only OTLP exporter for the worker. Never export model prompts."""

import os

from opentelemetry.trace import NoOpTracerProvider

provider = NoOpTracerProvider()


def configure():
    global provider
    url = os.getenv("RADAR_OTLP_ENDPOINT")
    if not url:
        return
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    if not url.startswith("https://"):
        raise ValueError("OTLP requires HTTPS")
    headers = (
        {"Authorization": os.environ["RADAR_OTLP_AUTH"]}
        if os.getenv("RADAR_OTLP_AUTH")
        else {}
    )
    provider = TracerProvider(
        resource=Resource.create({"service.name": "tariff-radar"})
    )
    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=url, headers=headers))
    )


def span(name):
    return provider.get_tracer("radar").start_as_current_span(
        name, record_exception=False, set_status_on_exception=False
    )
