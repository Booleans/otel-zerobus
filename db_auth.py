"""Mint a *downscoped* OAuth token for the Zerobus Direct Write API.

Databricks' native-OTLP ingestion authenticates with an OAuth 2.0
client-credentials token minted from a Unity Catalog service principal.
The token is scoped to the Zerobus Direct Write resource and further
downscoped (via `authorization_details`) to exactly the UC privileges
needed to write the target table.

Docs: https://docs.databricks.com/aws/en/ingestion/opentelemetry/configure
"""
from __future__ import annotations

import json

import requests


def build_authorization_details(catalog: str, schema: str, table: str) -> str:
    """JSON string granting the minimum UC privileges to write `table`."""
    return json.dumps(
        [
            {
                "type": "unity_catalog_privileges",
                "privileges": ["USE CATALOG"],
                "object_type": "CATALOG",
                "object_full_path": catalog,
            },
            {
                "type": "unity_catalog_privileges",
                "privileges": ["USE SCHEMA"],
                "object_type": "SCHEMA",
                "object_full_path": f"{catalog}.{schema}",
            },
            {
                "type": "unity_catalog_privileges",
                "privileges": ["SELECT", "MODIFY"],
                "object_type": "TABLE",
                "object_full_path": table,
            },
        ]
    )


def mint_zerobus_token(
    *,
    workspace_url: str,
    workspace_id: str,
    client_id: str,
    client_secret: str,
    catalog: str,
    schema: str,
    table: str,
    timeout: int = 30,
) -> str:
    """Return a short-lived (≈1h) bearer token for the Zerobus OTLP endpoint."""
    host = workspace_url.replace("https://", "").replace("http://", "").rstrip("/")
    token_url = f"https://{host}/oidc/v1/token"
    resp = requests.post(
        token_url,
        auth=(client_id, client_secret),
        data={
            "grant_type": "client_credentials",
            "scope": "all-apis",
            "resource": (
                f"api://databricks/workspaces/{workspace_id}/zerobusDirectWriteApi"
            ),
            "authorization_details": build_authorization_details(catalog, schema, table),
        },
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"Token request failed ({resp.status_code}): {resp.text}\n"
            f"  token_url={token_url}\n"
            "Check the service principal's client_id/secret and that it has "
            "USE CATALOG / USE SCHEMA / SELECT+MODIFY on the target table."
        )
    token = resp.json().get("access_token")
    if not token:
        raise RuntimeError(f"No access_token in response: {resp.text}")
    return token
