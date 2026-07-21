"""One-time setup for the Zerobus + OTel example.

Creates the Unity Catalog catalog/schema/metrics-table, a service principal
with an OAuth secret, grants it write access to the table, and writes the
credentials + endpoint into .env.

    python scripts/setup_databricks.py

Requires: an authenticated CLI profile (see README) with permission to create
the catalog/schema/table and a service principal in the workspace.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

# allow running as `python scripts/setup_databricks.py`
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import config  # noqa: E402
from db_sql import pick_warehouse, run_sql, workspace_client  # noqa: E402

REPO = pathlib.Path(__file__).resolve().parents[1]
DDL_TMPL = REPO / "sql" / "create_metrics_table.sql.tmpl"
ENV_FILE = REPO / ".env"
SP_DISPLAY_NAME = "nvidia-otel-zerobus-sp"
DATABRICKS_CLI = os.getenv("DATABRICKS_CLI", "databricks")


def ensure_uc_objects(w, warehouse_id: str) -> None:
    try:
        run_sql(w, warehouse_id, f"CREATE CATALOG IF NOT EXISTS {config.CATALOG}", "catalog")
    except RuntimeError as exc:
        print(f"  (catalog create skipped — using existing: {str(exc).splitlines()[0][:100]})")
    run_sql(
        w, warehouse_id,
        f"CREATE SCHEMA IF NOT EXISTS {config.CATALOG}.{config.SCHEMA}", "schema",
    )
    ddl = (
        DDL_TMPL.read_text()
        .replace("{{CATALOG}}", config.CATALOG)
        .replace("{{SCHEMA}}", config.SCHEMA)
        .replace("{{PREFIX}}", config.TABLE_PREFIX)
        .strip()
        .rstrip(";")
    )
    run_sql(w, warehouse_id, ddl, "create table")
    print(f"  UC objects ready -> {config.METRICS_TABLE}")


def ensure_service_principal(w):
    for sp in w.service_principals.list(filter=f'displayName eq "{SP_DISPLAY_NAME}"'):
        print(f"  Service principal exists: {sp.application_id} (id={sp.id})")
        return sp
    sp = w.service_principals.create(display_name=SP_DISPLAY_NAME)
    print(f"  Created service principal: {sp.application_id} (id={sp.id})")
    return sp


def create_oauth_secret(sp) -> str | None:
    """Best-effort: mint a workspace OAuth secret for the SP via the CLI."""
    cmd = [
        DATABRICKS_CLI, "service-principal-secrets-proxy", "create", str(sp.id),
        "--profile", config.PROFILE, "--output", "json",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode == 0 and proc.stdout.strip():
        try:
            return json.loads(proc.stdout).get("secret")
        except json.JSONDecodeError:
            pass
    print("  Could not auto-create an OAuth secret:")
    print("   ", (proc.stderr or proc.stdout).strip().splitlines()[-1] if (proc.stderr or proc.stdout).strip() else "(no output)")
    print(
        "  Create one manually in the UI: Settings -> Identity and access -> "
        f"Service principals -> {SP_DISPLAY_NAME} -> Secrets -> Generate secret,\n"
        "  then paste it into .env as DATABRICKS_CLIENT_SECRET."
    )
    return None


def grant(w, warehouse_id: str, app_id: str) -> None:
    for stmt in (
        f"GRANT USE CATALOG ON CATALOG {config.CATALOG} TO `{app_id}`",
        f"GRANT USE SCHEMA ON SCHEMA {config.CATALOG}.{config.SCHEMA} TO `{app_id}`",
        f"GRANT SELECT, MODIFY ON TABLE {config.METRICS_TABLE} TO `{app_id}`",
    ):
        run_sql(w, warehouse_id, stmt, "grant")
    print("  Granted USE CATALOG / USE SCHEMA / SELECT+MODIFY to the service principal")


def write_env(app_id: str, secret: str | None) -> None:
    kv = {
        "WORKSPACE_URL": config.WORKSPACE_URL,
        "WORKSPACE_ID": config.WORKSPACE_ID,
        "REGION": config.REGION,
        "DATABRICKS_PROFILE": config.PROFILE,
        "ZEROBUS_ENDPOINT": config.ZEROBUS_ENDPOINT,
        "CATALOG": config.CATALOG,
        "SCHEMA": config.SCHEMA,
        "TABLE_PREFIX": config.TABLE_PREFIX,
        "DATABRICKS_CLIENT_ID": app_id,
    }
    if secret:
        kv["DATABRICKS_CLIENT_SECRET"] = secret

    base = ENV_FILE if ENV_FILE.exists() else (REPO / ".env.example")
    lines = base.read_text().splitlines() if base.exists() else []
    seen, out = set(), []
    for line in lines:
        stripped = line.strip()
        if "=" in stripped and not stripped.startswith("#"):
            key = stripped.split("=", 1)[0].strip()
            if key in kv:
                out.append(f"{key}={kv[key]}")
                seen.add(key)
                continue
        out.append(line)
    for key, val in kv.items():
        if key not in seen:
            out.append(f"{key}={val}")
    ENV_FILE.write_text("\n".join(out) + "\n")
    print(f"  Wrote credentials + endpoint to {ENV_FILE}")


def main() -> None:
    w = workspace_client()
    me = w.current_user.me()
    print(f"Authenticated as {me.user_name}\n")

    wh = pick_warehouse(w)
    print(f"SQL warehouse: {wh.name} ({wh.id})")

    print("\n[1/4] Unity Catalog objects")
    ensure_uc_objects(w, wh.id)

    print("\n[2/4] Service principal")
    sp = ensure_service_principal(w)
    secret = create_oauth_secret(sp)

    print("\n[3/4] Grants")
    grant(w, wh.id, sp.application_id)

    print("\n[4/4] .env")
    write_env(sp.application_id, secret)

    print("\nSetup complete.")
    if secret:
        print("Next:  python send_direct.py   &&   python verify_landed.py")
    else:
        print("Add DATABRICKS_CLIENT_SECRET to .env, then:  python send_direct.py")


if __name__ == "__main__":
    main()
