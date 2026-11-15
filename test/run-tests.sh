#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CLI="$ROOT/bin/omarchy-rebuild"
fail() { echo "FAIL: $*" >&2; exit 1; }

omarchy plugin validate "$ROOT" || fail "plugin validate"

out="$("$CLI" scan --json)"
echo "$out" | jq -e '.ok == true' >/dev/null || fail "scan ok"
echo "$out" | jq -e '.extra_count | type == "number"' >/dev/null || fail "extra_count"
test -f "$HOME/.config/omarchy-rebuild/manifest.json" || fail "manifest missing"
test -x "$HOME/.config/omarchy-rebuild/rebuild.sh" || fail "rebuild.sh not executable"
grep -q '^#!/usr/bin/env bash' "$HOME/.config/omarchy-rebuild/rebuild.sh" || fail "shebang"
status="$("$CLI" status --json)"
echo "$status" | jq -e '.ok == true' >/dev/null || fail "status ok"
python3 "$ROOT/test/test_security.py" || fail "security tests"
python3 "$ROOT/test/test_scan.py" || fail "scan tests"
mode=$(stat -c '%a' "$HOME/.config/omarchy-rebuild/manifest.json")
[[ $mode == 600 ]] || fail "manifest mode $mode"
sdir=$(stat -c '%a' "$HOME/.config/omarchy-rebuild")
[[ $sdir == 700 ]] || fail "config dir mode $sdir"
echo "OK"
