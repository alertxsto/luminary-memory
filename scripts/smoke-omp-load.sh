#!/usr/bin/env bash
# Load the built omp plugin in a real omp and fail if the host refuses it.
# A plugin that imports something the host no longer exports passes every unit test and
# still cannot be installed (omp 19.4.9 dropped matchesKey from its TUI package).
# Needs omp on PATH, or OMP_BIN. An empty HOME means no config and no model: omp still
# loads extensions first, which is all this checks.
set -euo pipefail
plugin="$(cd "$(dirname "$0")/.." && pwd)/plugins/omp/dist/index.js"
test -s "$plugin" || { echo "Build the plugin first: npm run build"; exit 2; }
work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
cd "$work"
output="$(echo '{"type":"get_state"}' | HOME="$work" timeout 90 "${OMP_BIN:-omp}" --mode rpc --no-session -e "$plugin" 2>&1 || true)"
if grep -q "Failed to load extension" <<<"$output"; then
  echo "omp refused the Luminary plugin:"; grep "Failed to load extension" <<<"$output"; exit 1
fi
test -n "$output" || { echo "omp printed nothing; is it installed?"; exit 2; }
echo "omp loaded the Luminary plugin ($("${OMP_BIN:-omp}" --version 2>&1 | head -1))."
