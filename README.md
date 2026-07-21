# Pushing OpenTelemetry security metrics into Databricks via Zerobus

A minimal, **working** example that streams OpenTelemetry (OTLP) metrics straight
into a Unity Catalog Delta table using **Databricks Zerobus Ingest's native
OpenTelemetry endpoint** — no custom ingestion service, no Kafka, no Spark job.

The sample data is **security telemetry from an NVIDIA DGX SuperPOD**: failed
logins, blocked network connections, threat detections, privilege escalations,
data-egress volumes, and active privileged sessions.

> **The whole point:** Zerobus speaks OTLP natively. Any standard OpenTelemetry
> SDK or Collector can point at it and land data directly in the lakehouse. You
> instrument once with vendor-neutral OTel and choose storage separately.

---

## Architecture

```
        DGX SuperPOD security agent  (OpenTelemetry SDK — security_signals.py)
                          │  OTLP metrics (counters / histogram / gauge)
          ┌───────────────┴────────────────┐
          │                                 │
   MODE A · direct                   MODE B · via Collector
   (send_direct.py)                  (send_via_collector.py)
          │                                 │
   OTLP/gRPC + TLS                   plaintext OTLP → otelcol-contrib
   short-lived OAuth token           (oauth2client ext. auto-refreshes token)
          │                                 │
          ▼                                 ▼
                 Zerobus native-OTLP endpoint  (:443, TLS, OTLP/gRPC)
             7474645170178235.zerobus.us-west-2.cloud.databricks.com:443
                          │  Authorization: Bearer <token>
                          │  x-databricks-zerobus-table-name: <catalog.schema.table>
                          ▼
              Unity Catalog Delta table  (OTel v2 schema)
              dgx_zerobus_otel_catalog.security.dgx_otel_metrics
```

Both modes are functionally identical from Zerobus's perspective. **Mode A** is
the simplest thing that works (one process, a token that lasts ~1 h). **Mode B**
is the production shape: the app carries no Databricks credentials and the
Collector refreshes the OAuth token automatically — this is what you'd deploy at
scale (as a sidecar/agent, or a shared gateway that many DGX nodes send to).

---

## Proven in this workspace

Truncated the table, sent one batch through each path, and queried it back:

```
Total rows in table: 292

Rows by ingestion path (resource attribute 'ingest_path'):
  ingest_path  rows
  -----------  ----
  direct       147
  collector    145

Rows by metric type + name:
  metric_type  name                                 rows
  sum          security.network.blocked_conns       86
  sum          security.auth.failed_logins          69
  sum          security.threat.detections           53
  histogram    security.data.egress_bytes           53
  sum          security.privilege.escalations       23
  gauge        security.sessions.active_privileged  8
```

All three OTLP metric shapes (Sum, Histogram, Gauge) land in their typed columns;
datapoint attributes (`source.ip`, `user`, `dgx.node`, `severity`, …) land in the
`VARIANT` attribute columns.

---

## The security signals

`security_signals.py` simulates a DGX SuperPOD security agent emitting:

| Metric | OTel instrument | Meaning | Key attributes |
|---|---|---|---|
| `security.auth.failed_logins` | Counter → `sum` | Failed auth attempts | `user`, `source.ip`, `auth.method`, `dgx.node` |
| `security.network.blocked_conns` | Counter → `sum` | Firewall/IDS blocked connections | `source.ip`, `dest.port`, `protocol`, `dgx.node` |
| `security.threat.detections` | Counter → `sum` | Runtime threat detections | `severity`, `category`, `sensor`, `dgx.node` |
| `security.privilege.escalations` | Counter → `sum` | Privilege-escalation events | `user`, `mechanism`, `dgx.node` |
| `security.data.egress_bytes` | Histogram | Outbound transfer sizes (exfil signal) | `dgx.node`, `dest.geo`, `protocol` |
| `security.sessions.active_privileged` | ObservableGauge | Active root/sudo sessions | `dgx.node` |

Resource attributes (`service.name=dgx-security-agent`, `nvidia.dgx.cluster`,
`deployment.environment`, …) land in the `service_name` / `resource` columns.

To wire up **real** telemetry instead, keep the pipeline and point your existing
OTel-instrumented tools/collectors at it — nothing here is specific to synthetic
data.

---

## Prerequisites

- **Databricks CLI** ≥ 0.230 (`brew install databricks`), authenticated to the
  workspace:
  ```bash
  databricks auth login --host https://fevm-dgx-zerobus-otel.cloud.databricks.com \
    --profile fe-vm-dgx-zerobus-otel
  ```
- **Python ≥ 3.9** with [`uv`](https://docs.astral.sh/uv/) (or plain `pip`).
- Permission to create a schema/table and a service principal in the workspace
  (the setup script does this for you), plus a running **SQL warehouse**.
- Network egress to the Zerobus endpoint on **:443**.

---

## Quick start

```bash
# 1. install deps
uv venv && uv pip install -r requirements.txt
#    (or: pip install -r requirements.txt)
#    If pip/uv can't reach pypi.org (some corporate networks refuse it), install from
#    conda-forge instead — see "Notes & troubleshooting" at the bottom of this README.

# 2. one-time setup: creates the schema + metrics table, a service principal
#    (nvidia-otel-zerobus-sp) with an OAuth secret, grants it write access,
#    and writes credentials + endpoint into .env
python scripts/setup_databricks.py

# 3a. MODE A — direct to Zerobus
python send_direct.py

# 3b. MODE B — via a local OpenTelemetry Collector
./collector/run_collector.sh          # terminal 1 (downloads otelcol-contrib on first run)
python send_via_collector.py          # terminal 2

# 4. confirm the data landed
python verify_landed.py
```

That's it. `verify_landed.py` prints the row count, a breakdown by ingestion
path and metric, and the most recent rows with decoded attributes.

---

## How it works (the important bits)

**Endpoint.** Zerobus's OTLP endpoint is derived from the workspace ID + region:
`<workspace-id>.zerobus.<region>.cloud.databricks.com:443` (OTLP/**gRPC** only;
HTTP not yet supported).

**Table.** The target Delta table must exist first, with the exact OTel v2 schema
(`sql/create_metrics_table.sql.tmpl`) — typed structs for `gauge`/`sum`/
`histogram`/… plus `VARIANT` columns for attributes. Zerobus validates every
record against it and never auto-evolves the schema.

**Auth.** A service principal mints an OAuth token (`grant_type=client_credentials`)
scoped to the Zerobus Direct Write resource and **downscoped** via
`authorization_details` to exactly `USE CATALOG` + `USE SCHEMA` + `SELECT,MODIFY`
on the one table (`db_auth.py`). Two gRPC headers do the rest:
`authorization: Bearer …` and `x-databricks-zerobus-table-name: <catalog.schema.table>`.
Tokens last ~1 h — fine for Mode A; the Collector refreshes them for Mode B.

---

## Files

| File | Purpose |
|---|---|
| `config.py` | Central config (workspace, endpoint, table) from env / `.env` |
| `security_signals.py` | The OTel security-metrics producer (shared by both modes) |
| `db_auth.py` | Mints the downscoped Zerobus OAuth token |
| `otlp_runtime.py` | OTLP exporter wrapper with honest success/failure reporting |
| `send_direct.py` | **Mode A** — export straight to the Zerobus OTLP endpoint |
| `send_via_collector.py` | **Mode B** — export to a local Collector |
| `collector/collector-config.yaml` | Collector config (oauth2client + OTLP exporter) |
| `collector/run_collector.sh` | Fetches `otelcol-contrib` and runs it |
| `scripts/setup_databricks.py` | Creates table + service principal + grants; writes `.env` |
| `sql/create_metrics_table.sql.tmpl` | The OTel v2 metrics table DDL |
| `verify_landed.py` | Queries the table to prove data arrived |

---

## Configuration (`.env`)

`setup_databricks.py` writes this for you; see `.env.example` for the shape.

| Var | Value in this workspace |
|---|---|
| `WORKSPACE_URL` | `fevm-dgx-zerobus-otel.cloud.databricks.com` |
| `WORKSPACE_ID` | `7474645170178235` |
| `REGION` | `us-west-2` |
| `ZEROBUS_ENDPOINT` | `7474645170178235.zerobus.us-west-2.cloud.databricks.com:443` |
| `CATALOG` / `SCHEMA` / `TABLE_PREFIX` | `dgx_zerobus_otel_catalog` / `security` / `dgx` |
| `DATABRICKS_CLIENT_ID` / `DATABRICKS_CLIENT_SECRET` | the `nvidia-otel-zerobus-sp` OAuth creds |

`.env` contains a secret — it is gitignored; don't commit it.

---

## Notes & troubleshooting

- **Zerobus OTLP is in Beta** (and currently not billed). Metrics, logs, and
  traces are all supported; this example does metrics. Logs/traces work
  identically against their own tables (see the Databricks OTel docs for those
  DDLs) — add a `security.events` **logs** pipeline the same way if you want
  log-shaped security data too.
- **Visibility latency** is a few seconds (durability ack P50 ≤150 ms, queryable
  P50 ≤5 s). If `verify_landed.py` shows 0 rows immediately, wait and re-run.
- **Collector warning** `"otlp" alias is deprecated; use "otlp_grpc"` is
  harmless — the config matches the official Databricks docs. Rename the exporter
  to `otlp_grpc/metrics` to silence it.
- **`argument … cannot be combined with --host or --profile`** when logging in:
  use the flag form (`--host … --profile …`), not a positional host.
- **`pip` can't reach `pypi.org`** (some corporate networks SNI-filter it): install
  from conda-forge instead —
  `conda create -n otel -c conda-forge python=3.11 opentelemetry-sdk opentelemetry-exporter-otlp-proto-grpc databricks-sdk python-dotenv requests`.
- **Region matters:** client, workspace, and table should be co-located
  (`us-west-2` here) for best throughput.

## References

- [Zerobus Ingest overview](https://docs.databricks.com/aws/en/ingestion/zerobus-overview)
- [Configure OpenTelemetry (OTLP) clients → Unity Catalog](https://docs.databricks.com/aws/en/ingestion/opentelemetry/configure)
- [OTel ingestion table reference](https://docs.databricks.com/aws/en/ingestion/opentelemetry/table-reference)
