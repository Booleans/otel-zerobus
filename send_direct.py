"""Mode A - DIRECT: the OTel SDK exports security metrics straight to the
Databricks Zerobus native-OTLP endpoint, authenticated with a short-lived
(~1h) downscoped OAuth token minted from a service principal.

    python send_direct.py

This is the simplest path (no extra process). For long-running production
use, prefer the Collector (Mode B) which auto-refreshes the token.
"""
from __future__ import annotations

import logging

import grpc
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader

import config
from db_auth import mint_zerobus_token
from otlp_runtime import ReportingOTLPMetricExporter, export_and_report
from security_signals import build_resource, emit_security_metrics

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


def main() -> None:
    config.require_service_principal()
    print(f"Workspace    : https://{config.WORKSPACE_URL}")
    print(f"Zerobus OTLP : {config.ZEROBUS_ENDPOINT}")
    print(f"Target table : {config.METRICS_TABLE}\n")

    token = mint_zerobus_token(
        workspace_url=config.WORKSPACE_URL,
        workspace_id=config.WORKSPACE_ID,
        client_id=config.CLIENT_ID,
        client_secret=config.CLIENT_SECRET,
        catalog=config.CATALOG,
        schema=config.SCHEMA,
        table=config.METRICS_TABLE,
    )
    print("Minted downscoped Zerobus OAuth token (valid ~1h).\n")

    exporter = ReportingOTLPMetricExporter(
        endpoint=config.ZEROBUS_ENDPOINT,
        credentials=grpc.ssl_channel_credentials(),  # TLS to :443
        headers=(
            ("authorization", f"Bearer {token}"),
            ("x-databricks-zerobus-table-name", config.METRICS_TABLE),
        ),
        timeout=30,
    )
    # Long interval: this script drives a single manual export via force_flush().
    reader = PeriodicExportingMetricReader(exporter, export_interval_millis=3_600_000)
    provider = MeterProvider(resource=build_resource("direct"), metric_readers=[reader])

    counts = emit_security_metrics(provider, intensity=1)
    print(f"Recorded security events: {counts}\n")

    ok = export_and_report(provider, exporter, label="direct")
    if ok:
        print("\nNext: python verify_landed.py")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
