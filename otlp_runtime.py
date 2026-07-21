"""Shared OTLP export plumbing with clear success/failure reporting.

The stock OTLP exporter logs failures but doesn't raise, so a naive script can
print "done" even when Zerobus rejected the batch. This wrapper records the
outcome of the last export so the sender scripts can report it honestly.
"""
from __future__ import annotations

from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.sdk.metrics.export import MetricExportResult


class ReportingOTLPMetricExporter(OTLPMetricExporter):
    """OTLPMetricExporter that remembers the outcome of its last export()."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.last_result = None
        self.export_calls = 0

    def export(self, *args, **kwargs):
        result = super().export(*args, **kwargs)
        self.last_result = result
        self.export_calls += 1
        return result


def export_and_report(provider, exporter, *, label: str) -> bool:
    """Flush + export exactly once, then report whether the endpoint accepted it.

    shutdown() performs a single final collect + export and closes the exporter.
    Using it alone (rather than force_flush() followed by shutdown()) avoids
    exporting the same cumulative datapoints twice.
    """
    provider.shutdown()
    ok = exporter.export_calls > 0 and exporter.last_result == MetricExportResult.SUCCESS
    if ok:
        print(
            f"[{label}] Export SUCCEEDED — endpoint accepted the metrics "
            f"({exporter.export_calls} export call(s))."
        )
    else:
        print(
            f"[{label}] Export did NOT clearly succeed "
            f"(export_calls={exporter.export_calls}, last_result={exporter.last_result}). "
            f"See log lines above for the gRPC status."
        )
    return ok
