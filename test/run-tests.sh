#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CLI="$ROOT/bin/omarchy-rebuild"
fail() { echo "FAIL: $*" >&2; exit 1; }

omarchy plugin validate "$ROOT" || fail "plugin validate"

WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT
export HOME="$WORKDIR/home"
export XDG_CONFIG_HOME="$HOME/.config"
export XDG_STATE_HOME="$HOME/.local/state"
mkdir -p "$HOME" "$XDG_CONFIG_HOME" "$XDG_STATE_HOME"
UNIT_DIR="$HOME/.config/systemd/user"

out="$("$CLI" scan --json)"
echo "$out" | jq -e '.ok == true' >/dev/null || fail "scan ok"
echo "$out" | jq -e '.extra_count | type == "number"' >/dev/null || fail "extra_count"
test -f "$HOME/.config/omarchy-rebuild/manifest.json" || fail "manifest missing"
test -x "$HOME/.config/omarchy-rebuild/rebuild.sh" || fail "rebuild.sh not executable"
grep -q '^#!/usr/bin/env bash' "$HOME/.config/omarchy-rebuild/rebuild.sh" || fail "shebang"
test ! -e "$UNIT_DIR/omarchy-rebuild.timer" || fail "scan wrote timer unit"
test ! -e "$UNIT_DIR/omarchy-rebuild.service" || fail "scan wrote service unit"
status="$("$CLI" status --json)"
echo "$status" | jq -e '.ok == true' >/dev/null || fail "status ok"
echo "$status" | jq -e '.timer_enabled | type == "boolean"' >/dev/null || fail "timer_enabled"
test ! -e "$UNIT_DIR/omarchy-rebuild.timer" || fail "status wrote timer unit"
test ! -e "$UNIT_DIR/omarchy-rebuild.service" || fail "status wrote service unit"
python3 "$ROOT/test/test_security.py" || fail "security tests"
python3 "$ROOT/test/test_scan.py" || fail "scan tests"
mode=$(stat -c '%a' "$HOME/.config/omarchy-rebuild/manifest.json")
[[ $mode == 600 ]] || fail "manifest mode $mode"
sdir=$(stat -c '%a' "$HOME/.config/omarchy-rebuild")
[[ $sdir == 700 ]] || fail "config dir mode $sdir"
echo "OK"
