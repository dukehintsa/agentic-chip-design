#!/usr/bin/env bash
# selftest.sh -- check eda_tool.py's classification without any commercial tool (fake tools via bash -c).
# Course: Agentic Chip Design, labs/commercial/week08_wrap. Usage: ./selftest.sh   (exit 0 = all good)
set -u
here=$(cd "$(dirname "$0")" && pwd); w=${TMPDIR:-/tmp}/acd_wrap_selftest_$$; fail=0
check() { exp=$1; shift; got=$(python3 "$here/eda_tool.py" --feature fake --cwd "$w" --timeout 3 -- "$@" | python3 -c 'import json,sys;print(json.load(sys.stdin)["status"])')
          [ "$got" = "$exp" ] && echo "ok   $exp" || { echo "FAIL expected $exp got $got"; fail=1; }; }
check OK                  bash -c 'echo RESULT: PASS'
check LICENSE_UNAVAILABLE bash -c 'echo "Unable to checkout a license.  Vsim is closing."; exit 4'
check TOOL_ERROR          bash -c 'echo "xmelab: *F,CUMSTS: Timescale directive missing"; exit 2'
check TIMEOUT             bash -c 'sleep 10'
check OK                  bash -c 'echo "Error: License feature sde_all already expired."; echo done'  # fallback warning
check TOOL_ERROR          no_such_tool_xyz
rm -rf "$w"; exit $fail
