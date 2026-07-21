#!/usr/bin/env bash
# Start an OpenTelemetry Collector (contrib) that forwards metrics to Zerobus.
# Downloads otelcol-contrib into ./bin on first run if not already present.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
  echo "ERROR: .env not found. Run: python scripts/setup_databricks.py" >&2
  exit 1
fi
set -a; . ./.env; set +a

EXE="$(command -v otelcol-contrib || true)"
if [ -z "$EXE" ] && [ -x "./bin/otelcol-contrib" ]; then
  EXE="./bin/otelcol-contrib"
fi

if [ -z "$EXE" ]; then
  echo "otelcol-contrib not found; downloading latest release into ./bin ..."
  mkdir -p bin
  OS="$(uname -s | tr '[:upper:]' '[:lower:]')"
  ARCH="$(uname -m)"
  case "$ARCH" in
    x86_64|amd64) ARCH="amd64" ;;
    aarch64|arm64) ARCH="arm64" ;;
  esac
  VER="$(curl -sSL https://api.github.com/repos/open-telemetry/opentelemetry-collector-releases/releases/latest \
        | grep -oE '"tag_name": *"v[^"]+"' | head -1 | sed -E 's/.*"v([^"]+)".*/\1/')"
  URL="https://github.com/open-telemetry/opentelemetry-collector-releases/releases/download/v${VER}/otelcol-contrib_${VER}_${OS}_${ARCH}.tar.gz"
  echo "  $URL"
  curl -sSL "$URL" | tar -xz -C bin otelcol-contrib
  EXE="./bin/otelcol-contrib"
fi

echo "Collector      : $EXE"
echo "Listening      : 0.0.0.0:4317 (OTLP/gRPC)"
echo "Forwarding to  : ${ZEROBUS_ENDPOINT}"
echo "Target table   : ${CATALOG}.${SCHEMA}.${TABLE_PREFIX}_otel_metrics"
echo
exec "$EXE" --config collector/collector-config.yaml
