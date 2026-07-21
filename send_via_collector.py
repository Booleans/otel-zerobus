"""Mode B - COLLECTOR: the app exports OTLP to a local OpenTelemetry Collector
(localhost:4317, plaintext). The Collector forwards to Zerobus and refreshes
the OAuth token automatically. This is the production-shaped pattern: the app
carries no Databricks credentials.

Start the collector first (separate terminal):
    ./collector/run_collector.sh

Then:
    python send_via_collector.py
"""
from __future__ import annotations

import logging
import os

from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader

import config
from otlp_runtime import ReportingOTLPMetricExporter, export_and_report
from security_signals import build_resource, emit_security_metrics

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

COLLECTOR_ENDPOINT = os.getenv("COLLECTOR_ENDPOINT", "localhost:4317")


def main() -> None:
    print(f"Collector    : {COLLECTOR_ENDPOINT}  (plaintext OTLP/gRPC)")
    print(f"Forwards to  : {config.METRICS_TABLE}  (via Zerobus)\n")

    exporter = ReportingOTLPMetricExporter(
        endpoint=COLLECTOR_ENDPOINT, insecure=True, timeout=30
    )
    reader = PeriodicExportingMetricReader(exporter, export_interval_millis=3_600_000)
    provider = MeterProvider(resource=build_resource("collector"), metric_readers=[reader])

    counts = emit_security_metrics(provider, intensity=1)
    print(f"Recorded security events: {counts}\n")

    ok = export_and_report(provider, exporter, label="collector")
    if ok:
        print(
            "\nDelivered to the Collector (which forwards to Zerobus).\n"
            "Give it a few seconds, then: python verify_landed.py"
        )
    else:
        print("\nIs the collector running?  ./collector/run_collector.sh")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
