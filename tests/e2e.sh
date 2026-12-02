#!/usr/bin/env bash
# End-to-end test with a fake camera (no Pi needed; needs docker + the allsky-cull image).
#   FAKE_SAMPLES=<dir with Del_Black/Del_White/Keep1 .dng+.jpg> CULL_IMAGE=allsky-cull:test tests/e2e.sh
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
: "${FAKE_SAMPLES:?set FAKE_SAMPLES}"
: "${CULL_IMAGE:=allsky-cull:test}"
# under $HOME: snap-packaged docker cannot see /tmp
T="$(mktemp -d -p "${E2E_TMP:-$HOME}" allsky-e2e.XXXXXX)"; trap 'rm -rf "$T"' EXIT
export FAKE_SAMPLES ALLSKY_CONF_DIR="$T/conf" PATH="$REPO/tests/fake-bin:$PATH"
mkdir -p "$ALLSKY_CONF_DIR"
cat > "$ALLSKY_CONF_DIR/site.conf" <<EOF
INST_NUM=99
LOCATION=test
DATA_ROOT=$T/data
STAGING_ROOT=$T/staging
LEGACY_NAMING=no
CAMERAS=1
EXPOSURES="S:200 L:8000000"
EXPOSURE_GAP_S=0
CULL_IMAGE=$CULL_IMAGE
BUFFER_DAYS=7
EOF
E="$REPO/bin/allsky-edge"
S="$T/data/allsky99test_01"
pass() { printf '  \033[32mPASS\033[0m %s\n' "$*"; }
fail() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; exit 1; }
jq_last() { python3 -c "import json,sys;rows=[json.loads(l) for l in open(sys.argv[1])];print(json.dumps(rows[-2:]))" "$1"; }

echo "[1] uncalibrated camera: black/white frames must be KEPT (mark only)"
FAKE_SHORT=Del_Black FAKE_LONG=Del_White "$E" capture
DNGS=$(find "$S" -name '*.dng' | wc -l); [ "$DNGS" = 2 ] && pass "2 dng published" || fail "expected 2 dng, got $DNGS"
F=$(find "$S" -name 'frames_*.jsonl'); python3 - "$F" <<'EOF' && pass "labels UNCALIBRATED, culled=false, metadata merged" || fail "frames rows"
import json,sys
r=[json.loads(l) for l in open(sys.argv[1])]
assert len(r)==2, r
for x in r:
    assert x["cull_label"]=="UNCALIBRATED" and x["culled"] is False, x
    assert x["exposure_us_actual"] in (200,8000000) and x["sensor_temp_c"]==31.0, x
    assert x["dng_path"].startswith("20") and "/AllSkyImage/" in x["dng_path"], x
assert {x["cull_rule_label"] for x in r}=={"BLACK","WHITE"}, r
EOF
[ -z "$(find "$T/staging" -type f ! -name .capture.lock)" ] && pass "staging empty" || fail "staging not empty"

echo "[2] calibrated camera: black/white frames DELETED before publish, thumbnails kept"
"$E" set-thr --camera 1 --thr 150 >/dev/null
sleep 1
FAKE_SHORT=Del_Black FAKE_LONG=Del_White "$E" capture
DNGS=$(find "$S" -name '*.dng' | wc -l); [ "$DNGS" = 2 ] && pass "no new dng published" || fail "dng count $DNGS"
TH=$(find "$S" -path '*culled*' -name '*_thumb.png' | wc -l); [ "$TH" = 2 ] && pass "2 thumbnails" || fail "thumbs $TH"
python3 - "$F" <<'EOF' && pass "rows BLACK/WHITE culled=true, thumb_path set" || fail "culled rows"
import json,sys
r=[json.loads(l) for l in open(sys.argv[1])][-2:]
assert {x["cull_label"] for x in r}=={"BLACK","WHITE"}, r
assert all(x["culled"] and x["dng_path"] is None and x["thumb_path"] for x in r), r
EOF

echo "[3] good frames are kept"
sleep 1
FAKE_SHORT=Keep1 FAKE_LONG=Keep2 "$E" capture
DNGS=$(find "$S" -name '*.dng' | wc -l); [ "$DNGS" = 4 ] && pass "2 more dng published" || fail "dng count $DNGS"

echo "[4] camera failure -> error row, nothing published"
sleep 1
FAKE_FAIL=1 "$E" capture
python3 - "$F" <<'EOF' && pass "error rows recorded" || fail "error rows"
import json,sys
r=[json.loads(l) for l in open(sys.argv[1])][-2:]
assert all(x["capture_status"]=="error" and x["dng_path"] is None for x in r), r
EOF

echo "[5] leftover in staging (interrupted run) is processed by the next run"
mkdir -p "$T/staging/allsky99test_01/L"
cp "$FAKE_SAMPLES/Keep3.dng" "$T/staging/allsky99test_01/L/20200101000000_8004.dng"
sleep 1
FAKE_SHORT=Keep1 FAKE_LONG=Keep2 "$E" capture
[ -f "$S/202001/01/AllSkyImage/L/20200101000000_8004.dng" ] && pass "leftover published to its own day" || fail "leftover"

echo "[6] cleanup removes old days by name, keeps _station"
"$E" site-info >/dev/null
mkdir -p "$S/202001/02/AllSkyImage/S"
"$E" cleanup
[ ! -d "$S/202001" ] && pass "old day dirs removed" || fail "old days remain"
[ -f "$S/_station/site.yaml" ] && pass "_station/site.yaml kept" || fail "site.yaml gone"
grep -q 'camera_id: "allsky99test_01"' "$S/_station/site.yaml" && pass "site.yaml content" || fail "site.yaml content"
[ -f "$S/_station/camera_calib.csv" ] && pass "calibration copied to _station" || fail "calib copy"

echo "[7] monitor --once writes telemetry"
"$E" monitor --once >/dev/null
TF=$(find "$S/_station/telemetry" -name 'telemetry_*.jsonl'); [ -s "$TF" ] && pass "telemetry written" || fail "telemetry"
python3 - "$TF" <<'EOF' && pass "telemetry has sys metrics" || fail "telemetry content"
import json,sys
m={json.loads(l)["metric"] for l in open(sys.argv[1])}
assert {"load1","mem_used_pct","disk_used_pct"} <= m, m
EOF

echo "[8] legacy naming"
sed -i 's/LEGACY_NAMING=no/LEGACY_NAMING=yes/' "$ALLSKY_CONF_DIR/site.conf"
FAKE_SHORT=Keep1 FAKE_LONG=Keep2 "$E" capture
[ -n "$(find "$T/data/allsky99test" -name '*.dng' 2>/dev/null)" ] && pass "legacy stream allsky99test (no suffix)" || fail "legacy naming"

echo "ALL PASSED"
