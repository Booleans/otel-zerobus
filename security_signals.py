"""Synthetic DGX / GPU-cluster security telemetry, emitted as OpenTelemetry metrics.

This is the *instrumentation* half of the example. It knows nothing about
Databricks or Zerobus — it just records standard OTel metrics against a
MeterProvider. Whatever exporter that provider is wired to (direct-to-Zerobus
or a local OTel Collector) is where the data goes.

Scenario: a security agent running across an NVIDIA DGX SuperPOD emits
security signals for a SOC:

  * security.auth.failed_logins        (Counter)         -> `sum`   column
  * security.network.blocked_conns     (Counter)         -> `sum`   column
  * security.threat.detections         (Counter)         -> `sum`   column
  * security.privilege.escalations     (Counter)         -> `sum`   column
  * security.data.egress_bytes         (Histogram)       -> `histogram` column
  * security.sessions.active_privileged(ObservableGauge) -> `gauge` column

Each unique attribute combination is one metric time series, i.e. one row per
export in the Delta table.
"""
from __future__ import annotations

import random
from typing import Any, Dict, Iterable

from opentelemetry import metrics
from opentelemetry.metrics import CallbackOptions, Observation
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.resources import Resource

SERVICE_NAME = "dgx-security-agent"

# --- Scenario dimensions (NVIDIA DGX SuperPOD flavored) --------------------
DGX_NODES = [
    "dgx-h100-node-01",
    "dgx-h100-node-02",
    "dgx-h100-node-03",
    "dgx-h100-node-04",
]
USERS = [
    "root",
    "svc-trainer",
    "mlops-bot",
    "researcher-jdoe",
    "admin-ksmith",
    "contractor-ext",
]
AUTH_METHODS = ["ssh", "console", "api-token", "kubeconfig"]
SOURCE_IPS = [
    "10.20.3.11", "10.20.3.42", "10.20.7.8", "192.168.50.9",
    "203.0.113.14", "198.51.100.7", "45.148.10.3", "185.220.101.9",
]
THREAT_CATEGORIES = [
    "malware", "intrusion", "data-exfiltration", "crypto-mining", "container-escape",
]
SEVERITIES = ["low", "medium", "high", "critical"]
SENSORS = ["falco", "suricata", "ngc-scanner"]
ESCALATION_MECHANISMS = ["sudo", "setuid", "container-breakout", "kernel-exploit"]
DEST_GEOS = ["internal", "US", "CN", "RU", "unknown"]
EGRESS_PROTOCOLS = ["https", "ssh", "tcp", "udp"]


def build_resource(ingest_path: str | None = None) -> Resource:
    """Resource attributes land in the table's `resource` / `service_name` columns.

    `ingest_path` (e.g. "direct" or "collector") is an optional custom attribute
    so you can tell which delivery path a row arrived through.
    """
    attrs = {
        "service.name": SERVICE_NAME,
        "service.namespace": "nvidia-soc",
        "service.version": "1.4.2",
        "deployment.environment": "production",
        "host.name": "soc-collector-agent-01",
        "nvidia.dgx.cluster": "dgx-superpod-a",
    }
    if ingest_path:
        attrs["ingest_path"] = ingest_path
    return Resource.create(attrs)


def emit_security_metrics(
    provider: MeterProvider,
    *,
    seed: int | None = None,
    intensity: int = 1,
) -> Dict[str, int]:
    """Record one batch of synthetic security metrics onto `provider`.

    `intensity` multiplies the number of simulated events. Returns a small
    summary of how many events were recorded (for logging).
    """
    rng = random.Random(seed)
    meter = provider.get_meter("nvidia.dgx.security", "1.0.0")

    failed_logins = meter.create_counter(
        "security.auth.failed_logins",
        unit="{attempt}",
        description="Failed authentication attempts against DGX nodes",
    )
    blocked_conns = meter.create_counter(
        "security.network.blocked_conns",
        unit="{connection}",
        description="Inbound connections blocked by host firewall / IDS",
    )
    threats = meter.create_counter(
        "security.threat.detections",
        unit="{detection}",
        description="Threat detections raised by runtime security sensors",
    )
    escalations = meter.create_counter(
        "security.privilege.escalations",
        unit="{event}",
        description="Privilege-escalation events observed on DGX nodes",
    )
    egress = meter.create_histogram(
        "security.data.egress_bytes",
        unit="By",
        description="Outbound transfer sizes (exfiltration signal)",
    )

    # ObservableGauge: current count of active privileged sessions per node,
    # read from `session_state` at collection time (i.e. on force_flush()).
    session_state: Dict[str, int] = {node: rng.randint(0, 6) for node in DGX_NODES}

    def _sessions_callback(_: CallbackOptions) -> Iterable[Observation]:
        return [
            Observation(count, {"dgx.node": node})
            for node, count in session_state.items()
        ]

    meter.create_observable_gauge(
        "security.sessions.active_privileged",
        callbacks=[_sessions_callback],
        unit="{session}",
        description="Active privileged (root/sudo) sessions per DGX node",
    )

    counts = {
        "failed_logins": 0,
        "blocked_conns": 0,
        "threats": 0,
        "escalations": 0,
        "egress_records": 0,
        "active_session_gauges": len(session_state),
    }

    # --- Failed logins ---------------------------------------------------
    for _ in range(35 * intensity):
        failed_logins.add(
            rng.randint(1, 4),
            {
                "user": rng.choice(USERS),
                "source.ip": rng.choice(SOURCE_IPS),
                "auth.method": rng.choice(AUTH_METHODS),
                "dgx.node": rng.choice(DGX_NODES),
            },
        )
        counts["failed_logins"] += 1

    # --- Blocked connections --------------------------------------------
    for _ in range(45 * intensity):
        blocked_conns.add(
            rng.randint(1, 12),
            {
                "source.ip": rng.choice(SOURCE_IPS),
                "dest.port": rng.choice([22, 443, 6443, 2049, 8080, 9999]),
                "protocol": rng.choice(["tcp", "udp"]),
                "dgx.node": rng.choice(DGX_NODES),
            },
        )
        counts["blocked_conns"] += 1

    # --- Threat detections ----------------------------------------------
    for _ in range(30 * intensity):
        threats.add(
            1,
            {
                "severity": rng.choices(SEVERITIES, weights=[5, 3, 2, 1])[0],
                "category": rng.choice(THREAT_CATEGORIES),
                "sensor": rng.choice(SENSORS),
                "dgx.node": rng.choice(DGX_NODES),
            },
        )
        counts["threats"] += 1

    # --- Privilege escalations ------------------------------------------
    for _ in range(12 * intensity):
        escalations.add(
            1,
            {
                "user": rng.choice(USERS),
                "mechanism": rng.choice(ESCALATION_MECHANISMS),
                "dgx.node": rng.choice(DGX_NODES),
            },
        )
        counts["escalations"] += 1

    # --- Egress volume histogram ----------------------------------------
    for _ in range(40 * intensity):
        # log-normal-ish sizes; occasional large transfer = potential exfil
        size = int(rng.lognormvariate(11, 2.2))
        egress.record(
            size,
            {
                "dgx.node": rng.choice(DGX_NODES),
                "dest.geo": rng.choices(DEST_GEOS, weights=[6, 3, 1, 1, 1])[0],
                "protocol": rng.choice(EGRESS_PROTOCOLS),
            },
        )
        counts["egress_records"] += 1

    return counts
