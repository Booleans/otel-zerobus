"""Central configuration, loaded from environment / .env.

Defaults are pre-filled for the NVIDIA DGX test workspace
(https://fevm-dgx-zerobus-otel.cloud.databricks.com) so the example runs
out of the box; override anything via environment variables or .env.
"""
from __future__ import annotations

import os

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # dotenv is optional at import time
    pass


# --- Workspace ------------------------------------------------------------
WORKSPACE_URL = os.getenv("WORKSPACE_URL", "fevm-dgx-zerobus-otel.cloud.databricks.com")
WORKSPACE_ID = os.getenv("WORKSPACE_ID", "7474645170178235")
REGION = os.getenv("REGION", "us-west-2")
PROFILE = os.getenv("DATABRICKS_PROFILE", "fe-vm-dgx-zerobus-otel")

# --- Unity Catalog target -------------------------------------------------
CATALOG = os.getenv("CATALOG", "dgx_zerobus_otel_catalog")
SCHEMA = os.getenv("SCHEMA", "security")
TABLE_PREFIX = os.getenv("TABLE_PREFIX", "dgx")

# The OTLP metrics table name is fixed by the OTel-for-Zerobus convention:
#   <catalog>.<schema>.<prefix>_otel_metrics
METRICS_TABLE = f"{CATALOG}.{SCHEMA}.{TABLE_PREFIX}_otel_metrics"

# --- Zerobus native-OTLP gRPC endpoint ------------------------------------
#   <workspace-id>.zerobus.<region>.cloud.databricks.com:443
ZEROBUS_ENDPOINT = os.getenv(
    "ZEROBUS_ENDPOINT",
    f"{WORKSPACE_ID}.zerobus.{REGION}.cloud.databricks.com:443",
)

# --- Service principal (OAuth M2M) ----------------------------------------
CLIENT_ID = os.getenv("DATABRICKS_CLIENT_ID", "")
CLIENT_SECRET = os.getenv("DATABRICKS_CLIENT_SECRET", "")


def require_service_principal() -> None:
    """Fail fast with a helpful message if SP credentials are missing."""
    if not CLIENT_ID or not CLIENT_SECRET:
        raise SystemExit(
            "DATABRICKS_CLIENT_ID / DATABRICKS_CLIENT_SECRET are not set.\n"
            "Run  python scripts/setup_databricks.py  to create the service "
            "principal and populate .env, or paste an existing OAuth secret into .env."
        )
