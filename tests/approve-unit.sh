#!/usr/bin/env bash
# Tests for server/approve-unit.sh against a fake Syncthing CLI (no Syncthing needed).
#   tests/approve-unit.sh
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
export FAKE_ST_STATE="$T/state.json" ST_CLI="python3 $REPO/tests/fake-st/syncthing.py cli"
A="$REPO/server/approve-unit.sh"
ROOT=/srv/AllSkyData
ME=SERVERA-AAAAAAA-AAAAAAA-AAAAAAA-AAAAAAA-AAAAAAA-AAAAAAA-AAAAAAA
PI1=PIONEAA-BBBBBBB-CCCCCCC-DDDDDDD-EEEEEEE-FFFFFFF-GGGGGGG-HHHHHHH
PI2=PITWOAA-BBBBBBB-CCCCCCC-DDDDDDD-EEEEEEE-FFFFFFF-GGGGGGG-HHHHHHH
pass() { printf '  \033[32mPASS\033[0m %s\n' "$*"; }
fail() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; exit 1; }
reset() {  # reset [folders-json] [devices-json]
  printf '{"myID":"%s","connected":["%s"],"devices":[{"deviceID":"%s","name":"server","addresses":["dynamic"]}%s],"folders":%s}' \
    "$ME" "$PI1" "$ME" "${2:-}" "${1:-[]}" > "$FAKE_ST_STATE"
  rm -f "$FAKE_ST_STATE.log"
}
q() { python3 -c "import json,sys;s=json.load(open(sys.argv[1]));print(eval(sys.argv[2]))" "$FAKE_ST_STATE" "$1"; }
f1() { q "[f for f in s['folders'] if f['id']=='$1'][0]['$2']"; }
nchanges() { [ -f "$FAKE_ST_STATE.log" ] && wc -l < "$FAKE_ST_STATE.log" | tr -d ' ' || echo 0; }

echo "[1] new unit: device + receiveonly/ignoreDelete folder at ROOT/UNIT"
reset
"$A" --root $ROOT "$PI1" allsky05abcd-01 > "$T/out" || { cat "$T/out"; fail "exit code"; }
[ "$(f1 allsky05abcd-01 type)" = receiveonly ] && [ "$(f1 allsky05abcd-01 ignoreDelete)" = True ] \
  && [ "$(f1 allsky05abcd-01 path)" = $ROOT/allsky05abcd-01 ] || fail "folder settings"
[ "$(q "len([d for d in s['devices'] if d['name']=='allsky05abcd-01'])")" = 1 ] || fail "device added"
# ignore-delete must be set before the device is attached
tail -1 "$FAKE_ST_STATE.log" | grep -q '^config folders allsky05abcd-01 devices add' || { cat "$FAKE_ST_STATE.log"; fail "order"; }
grep -q 'allsky05abcd-01 .*OK' "$T/out" || { cat "$T/out"; fail "final check"; }
pass "created, settings correct, device attached last"

echo "[2] re-run is idempotent"
rm -f "$FAKE_ST_STATE.log"
"$A" --root $ROOT "$PI1" allsky05abcd-01 > /dev/null
[ "$(nchanges)" = 0 ] && pass "no changes" || fail "changed something: $(cat "$FAKE_ST_STATE.log")"

echo "[3] existing sendreceive + ignoreDelete=false (accepted in the web UI) is fixed"
reset '[{"id":"allsky03x-02","label":"allsky03x-02","path":"~/AllSkyData/allsky03x-02","type":"sendreceive","ignoreDelete":false,"paused":false,"devices":[{"deviceID":"'$ME'"},{"deviceID":"'$PI1'"}]}]' \
      ',{"deviceID":"'$PI1'","name":"allsky03x-02","addresses":["dynamic"]}'
HOME_FAKE="$T/home"
HOME="$HOME_FAKE" "$A" "$PI1" allsky03x-02 > "$T/out" || { cat "$T/out"; fail "exit code"; }
[ "$(f1 allsky03x-02 type)" = receiveonly ] && [ "$(f1 allsky03x-02 ignoreDelete)" = True ] || fail "not fixed"
head -1 "$FAKE_ST_STATE.log" | grep -q ignore-delete || fail "ignore-delete must be set first"
pass "fixed (ignore-delete first), default root = ~/AllSkyData"

echo "[4] existing folder at another path: stop, change nothing"
reset '[{"id":"u-01","label":"u-01","path":"/wrong/u-01","type":"receiveonly","ignoreDelete":true,"paused":false,"devices":[{"deviceID":"'$ME'"},{"deviceID":"'$PI1'"}]}]'
if "$A" --root $ROOT "$PI1" u-01 > "$T/out" 2>&1; then fail "should fail"; fi
grep -q "already exists at /wrong/u-01" "$T/out" && [ "$(nchanges)" = 0 ] && pass "refused" || { cat "$T/out"; fail "message/changes"; }

echo "[5] folder shared with another Pi: stop"
reset '[{"id":"u-01","label":"u-01","path":"'$ROOT'/u-01","type":"receiveonly","ignoreDelete":true,"paused":false,"devices":[{"deviceID":"'$ME'"},{"deviceID":"'$PI2'"}]}]'
if "$A" --root $ROOT "$PI1" u-01 > "$T/out" 2>&1; then fail "should fail"; fi
grep -q "shared with another device" "$T/out" && pass "refused" || { cat "$T/out"; fail "message"; }

echo "[6] invalid input"
reset
"$A" --root $ROOT NOT-AN-ID u-01 >/dev/null 2>&1 && fail "bad device ID accepted"
"$A" --root $ROOT "$PI1" '../x' >/dev/null 2>&1 && fail "bad unit name accepted"
"$A" --root $ROOT "$ME" u-01 >/dev/null 2>&1 && fail "server's own ID accepted"
"$A" --root $ROOT "$(echo $PI1 | tr A-Z a-z)" u-01 >/dev/null || fail "lower-case ID rejected"
pass "bad IDs / names rejected, lower-case ID accepted"

echo "[7] --dry-run changes nothing"
reset
"$A" --dry-run --root $ROOT "$PI1" u-02 > "$T/out"
[ "$(nchanges)" = 0 ] && grep -q "folders add" "$T/out" && pass "printed, not applied" || fail "dry run"

echo "[8] --address adds a fixed address once"
reset
"$A" --root $ROOT --address tcp://100.64.0.5:22000 "$PI1" u-03 >/dev/null
"$A" --root $ROOT --address tcp://100.64.0.5:22000 "$PI1" u-03 >/dev/null
[ "$(q "[d for d in s['devices'] if d['deviceID']=='$PI1'][0]['addresses']")" = "['dynamic', 'tcp://100.64.0.5:22000']" ] \
  && pass "address added once" || fail "addresses"

echo "[9] --check: all folders under root, NG -> exit 1, other folders ignored"
reset '[{"id":"good","label":"good","path":"'$ROOT'/good","type":"receiveonly","ignoreDelete":true,"paused":false,"devices":[{"deviceID":"'$ME'"},{"deviceID":"'$PI1'"}]},
        {"id":"bad","label":"bad","path":"'$ROOT'/bad","type":"sendreceive","ignoreDelete":false,"paused":false,"devices":[{"deviceID":"'$ME'"},{"deviceID":"'$PI2'"}]},
        {"id":"abcde-12345","label":"abcde-12345","path":"~/AllSkyData/allsky01old","type":"receiveonly","ignoreDelete":true,"paused":false,"devices":[{"deviceID":"'$ME'"},{"deviceID":"'$PI2'"}]},
        {"id":"nested","label":"nested","path":"~/AllSkyData/sub/nested","type":"receiveonly","ignoreDelete":true,"paused":false,"devices":[{"deviceID":"'$ME'"},{"deviceID":"'$PI1'"}]},
        {"id":"backup","label":"backup","path":"/mnt/other","type":"sendonly","ignoreDelete":true,"paused":false,"devices":[{"deviceID":"'$ME'"}]}]'
if HOME=/srv "$A" --check > "$T/out"; then fail "should exit 1"; fi
grep -q '^good .*yes *OK' "$T/out" && grep -q '^bad .*NG: type should be receiveonly; ignoreDelete should be true' "$T/out" \
  && grep -q '^allsky01old \[abcde-12345\] .*no *OK' "$T/out" && grep -q '^nested .*NG: path .* is not directly under' "$T/out" \
  && ! grep -q '^backup' "$T/out" || { cat "$T/out"; fail "check output"; }
"$A" --check --root $ROOT good >/dev/null && HOME=/srv "$A" --check allsky01old >/dev/null \
  && pass "OK/NG, legacy random IDs OK, lookup by dir name, folders outside root ignored" || fail "single unit check"

echo "[10] --pending runs"
"$A" --pending >/dev/null && pass "ok" || fail "pending"

echo "all approve-unit tests passed"
