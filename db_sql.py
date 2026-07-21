"""Tiny helpers for running SQL against the workspace via the Databricks SDK,
used by scripts/setup_databricks.py and verify_landed.py.
"""
from __future__ import annotations

import time

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementState

import config


def workspace_client() -> WorkspaceClient:
    return WorkspaceClient(profile=config.PROFILE)


def pick_warehouse(w: WorkspaceClient):
    warehouses = list(w.warehouses.list())
    if not warehouses:
        raise SystemExit(
            "No SQL warehouse found in the workspace. Create a (serverless) "
            "SQL warehouse in the Databricks UI and re-run."
        )

    def is_running(wh) -> bool:
        state = getattr(wh.state, "value", wh.state)
        return str(state).upper().endswith("RUNNING")

    for wh in warehouses:
        if is_running(wh):
            return wh
    return warehouses[0]  # stopped warehouses auto-start on first query


def run_sql(w: WorkspaceClient, warehouse_id: str, statement: str, label: str = ""):
    """Execute one SQL statement, poll to completion, return (columns, rows)."""
    resp = w.statement_execution.execute_statement(
        warehouse_id=warehouse_id, statement=statement, wait_timeout="50s"
    )
    while resp.status and resp.status.state in (
        StatementState.PENDING,
        StatementState.RUNNING,
    ):
        time.sleep(2)
        resp = w.statement_execution.get_statement(resp.statement_id)

    state = resp.status.state if resp.status else None
    if state != StatementState.SUCCEEDED:
        err = resp.status.error if resp.status else None
        raise RuntimeError(
            f"SQL failed{f' ({label})' if label else ''}: state={state} error={err}\n"
            f"  statement: {statement[:200]}"
        )

    cols = []
    if resp.manifest and resp.manifest.schema and resp.manifest.schema.columns:
        cols = [c.name for c in resp.manifest.schema.columns]
    rows = resp.result.data_array if (resp.result and resp.result.data_array) else []
    return cols, rows
