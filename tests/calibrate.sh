#!/usr/bin/env bash
# `allsky-edge calibrate` with a fake docker: progress must appear while the container runs (it used to
# be printed only at the end), the result is applied, and too few dark frames removes the entry.
# Needs bash + python3 only (no Pi, no docker).   tests/calibrate.sh
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d "${TMPDIR:-/tmp}/allsky-calib.XXXXXX")"; trap 'rm -rf "$T"' EXIT
pass=0 fail=0
ok()  { echo "ok   $1"; pass=$((pass+1)); }
bad() { echo "FAIL $1"; fail=$((fail+1)); }

mkdir -p "$T/bin" "$T/conf"
cat >"$T/bin/docker" <<'EOF'
#!/bin/sh
# fake: `docker run ... -v HOST:/calib IMAGE calibrate /data --site S --n N ...`
[ "$1" = image ] && { echo 0.2.1+test; exit 0; }
calib= site= n_dark="${FAKE_N_DARK:-63}"
prev=
for a in "$@"; do
  case "$prev" in -v) case "$a" in *:/calib) calib="${a%:/calib}" ;; esac ;; --site) site="$a" ;; esac
  prev="$a"
done
echo "  20/40"; sleep 2
echo "  40/40"
echo "→ read_noise ≈ 95.0；thr_black = 95.0 × 1.6 = 152.0"
printf 'site,n,n_dark,read_noise,factor,thr_black\n%s,40,%s,95.0,1.6,152.0\n' "$site" "$n_dark" >"$calib/camera_calib.csv"
EOF
chmod +x "$T/bin/docker"
cat >"$T/conf/site.conf" <<EOF
INST_NUM=99
LOCATION=test
DATA_ROOT=$T/data
STAGING_ROOT=$T/staging
UNIT_NO=1
SYNC_ENABLED=no
EOF
D="$T/data/allsky99test-01/202612/19/AllSkyImage/S"; mkdir -p "$D"
for i in $(seq 10 69); do : >"$D/202612190${i}00_1000.dng"; done
export ALLSKY_CONF_DIR="$T/conf" PATH="$T/bin:$REPO/tests/fake-bin:$PATH"
E="$REPO/bin/allsky-edge"
stamp() { while IFS= read -r l; do printf '%s %s\n' "$(date +%s)" "$l"; done; }

# ---- C1 progress streams, result applied ---------------------------------------------------
"$E" calibrate --n 40 2>&1 | stamp >"$T/out"
t1=$(awk '/ 20\/40 /{print $1; exit}' "$T/out"); t2=$(awk '/ 40\/40 /{print $1; exit}' "$T/out")
[ -n "$t1" ] && [ -n "$t2" ] && [ $((t2 - t1)) -ge 1 ] && ok "C1 progress printed while running" \
  || { bad "C1 progress streamed (t1=$t1 t2=$t2)"; cat "$T/out"; }
grep -q '20/40   .* min elapsed, about .* min left' "$T/out" && ok "C1 progress has elapsed + ETA" || bad "C1 ETA"
grep -q 'Measuring 40 randomly chosen' "$T/out" && ok "C1 start message" || bad "C1 start message"
grep -q 'Culling is now ACTIVE for allsky99test-01 (thr_black=152.0)' "$T/out" && ok "C1 culling active" || bad "C1 active"
grep -q '^allsky99test-01,40,63,' "$T/conf/camera_calib.csv" && ok "C1 calib row kept" || bad "C1 calib row"

# ---- C2 too few dark frames: entry removed --------------------------------------------------
FAKE_N_DARK=3 "$E" calibrate --n 40 >"$T/out" 2>&1; rc=$?
[ $rc = 1 ] && grep -q 'fewer than 5 dark frames' "$T/out" && ok "C2 too few dark frames: exit 1" || bad "C2 rc=$rc"
grep -q '^allsky99test-01,' "$T/conf/camera_calib.csv" && bad "C2 entry still there" || ok "C2 entry removed"

echo "passed $pass, failed $fail"
[ $fail -eq 0 ]
