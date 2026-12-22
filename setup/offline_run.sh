#!/usr/bin/env bash
# Run a command with NO network access except loopback (Linux user namespaces, no sudo).
# A private llama-server is started inside the same namespace, so the agent can only talk
# to the local model. Proves an agent flow is truly offline.
#
#   bash setup/offline_run.sh python labs/week08/run_agent.py
#
set -euo pipefail
[ $# -ge 1 ] || { echo "usage: $0 <command...>"; exit 2; }
HERE="$(cd "$(dirname "$0")" && pwd)"
exec unshare --user --map-root-user --net bash -c '
  set -e
  ip link set lo up 2>/dev/null || true
  if curl -s -m 3 https://example.com >/dev/null 2>&1; then echo "[offline] ERROR: internet reachable"; exit 3; fi
  echo "[offline] network namespace active: internet unreachable, loopback up"
  LOG=$(mktemp); bash "'"$HERE"'/start_llm.sh" >"$LOG" 2>&1 &
  SRV=$!
  trap "kill $SRV 2>/dev/null; wait $SRV 2>/dev/null" EXIT
  for i in $(seq 900); do curl -s -m 2 127.0.0.1:${ACD_PORT:-8080}/health | grep -q ok && break; sleep 1; done
  curl -s -m 2 127.0.0.1:${ACD_PORT:-8080}/health | grep -q ok || { echo "[offline] LLM failed to start"; tail "$LOG"; exit 4; }
  echo "[offline] local LLM ready"
  set +e; "$@"; rc=$?
  exit $rc
' bash "$@"
