from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

_tracing_configured = False
_httpx_instrumented = False


def build_service_name(prefix: str, service_name: str) -> str:
    prefix = prefix.strip()
    return f"{prefix}.{service_name}" if prefix else service_name


def configure_tracing(service_name: str, otlp_endpoint: str, insecure: bool) -> None:
    global _tracing_configured
    if _tracing_configured:
        return

    if not otlp_endpoint.strip():
        return

    resource = Resource.create({"service.name": service_name})
    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(endpoint=otlp_endpoint, insecure=insecure)
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    _tracing_configured = True


def instrument_fastapi(app) -> None:
    FastAPIInstrumentor.instrument_app(app)


def instrument_httpx() -> None:
    global _httpx_instrumented
    if _httpx_instrumented:
        return

    HTTPXClientInstrumentor().instrument()
    _httpx_instrumented = True
