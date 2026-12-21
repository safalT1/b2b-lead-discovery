#!/bin/sh
# Generates frontend/js/config.js during Render Static Site build from API_BASE_URL env var.
set -e
BASE="${API_BASE_URL:-}"
# Strip trailing slash if present
BASE="${BASE%/}"
cat > "$(dirname "$0")/js/config.js" <<EOF
window.__LEADBOT_CONFIG__ = {
  API_BASE_URL: "${BASE}",
};
EOF
echo "Configured frontend API_BASE_URL='${BASE:-<same-origin>}'"
