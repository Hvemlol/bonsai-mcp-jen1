#!/usr/bin/env bash
# Build the Blender add-on zip for the Bonsai MCP bridge.
#
# The bridge dispatcher imports `ifc_metadata_core`, so the zip ships both
# packages as siblings. When Blender extracts the zip into its addons/
# directory, both end up on sys.path and `import ifc_metadata_core` works
# without a separate pip install in Blender's Python.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$REPO_ROOT/bonsai_mcp_bridge.zip"

cd "$REPO_ROOT"

if [[ ! -d bonsai_mcp_bridge || ! -d ifc_metadata_core ]]; then
    echo "error: expected bonsai_mcp_bridge/ and ifc_metadata_core/ at $REPO_ROOT" >&2
    exit 1
fi

rm -f "$OUT"
zip -r "$OUT" \
    bonsai_mcp_bridge \
    ifc_metadata_core \
    -x "*/__pycache__/*" "*.pyc"

echo "wrote $OUT"
