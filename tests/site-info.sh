#!/usr/bin/env bash
# site.yaml `system` block (hardware / software inventory) with a fake /proc + /sys and fake commands.
# Needs bash + python3 only (no Pi, no docker).   tests/site-info.sh
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d "${TMPDIR:-/tmp}/allsky-siteinfo.XXXXXX")"; trap 'rm -rf "$T"' EXIT
pass=0 fail=0
ok()  { echo "ok   $1"; pass=$((pass+1)); }
bad() { echo "FAIL $1"; fail=$((fail+1)); }
has() { if grep -qE -- "$2" "$Y"; then ok "$1"; else bad "$1"; echo "     no match for [$2]"; fi; }

# ---- fake system ---------------------------------------------------------------------------
R="$T/root"; B="$T/bin"
mkdir -p "$R/proc/device-tree" "$R/etc" "$R/sys/block/mmcblk0/device" "$B" "$T/conf" "$T/data"
printf 'Raspberry Pi 4 Model B Rev 1.5\0' >"$R/proc/device-tree/model"
printf '10000000a1b2c3d4\0' >"$R/proc/device-tree/serial-number"
printf 'processor\t: 0\nRevision\t: d03115\nSerial\t\t: 10000000a1b2c3d4\nModel\t\t: Raspberry Pi 4 Model B Rev 1.5\n' >"$R/proc/cpuinfo"
printf 'MemTotal:        7999820 kB\nMemFree:  1 kB\n' >"$R/proc/meminfo"
printf 'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nVERSION_ID="13"\n' >"$R/etc/os-release"
echo 13.2 >"$R/etc/debian_version"
echo 249737216 >"$R/sys/block/mmcblk0/size"                        # 127.9 GB
D="$R/sys/block/mmcblk0/device"
echo SD >"$D/type"; echo SN128 >"$D/name"; echo 0x000003 >"$D/manfid"; echo 0x5344 >"$D/oemid"
echo 01/2024 >"$D/date"; echo 0x8a3c11f2 >"$D/serial"

cat >"$B/findmnt" <<'EOF'
#!/bin/sh
echo /dev/mmcblk0p2
EOF
cat >"$B/lsblk" <<'EOF'
#!/bin/sh
echo mmcblk0
EOF
cat >"$B/vcgencmd" <<'EOF'
#!/bin/sh
case "$1" in
  version) printf 'Mar 17 2025 10:50:39 \nCopyright (c) 2012 Broadcom\nversion 2bb2ae640f39 (clean) (release) (start)\n' ;;
  bootloader_version) printf '2025/02/12 10:51:52\nversion 2b4bd9fc (release)\ntimestamp 1739357512\nupdate-time 1740000000\n' ;;
  *) exit 1 ;;
esac
EOF
cat >"$B/dpkg-query" <<'EOF'
#!/bin/sh
printf 'ii |rpicam-apps-lite|%s\nii |libcamera0.5|0.5.1+rpt20250722-1\nii |python3|3.13.5-1\n' "${FAKE_RPICAM_PKG:-1.9.0-1}"
printf 'rc |rpi-connect-lite|2.6.1\nii |rpi-connect|2.16.0\nii |syncthing|1.29.5\nii |docker-ce|5:28.3.2-1~debian.13~trixie\n'
echo "dpkg-query: no packages found matching tailscale" >&2
exit 1
EOF
cat >"$B/docker" <<'EOF'
#!/bin/sh
[ -n "${FAKE_DOCKER_FAIL:-}" ] && { echo "permission denied while trying to connect to the Docker daemon socket" >&2; exit 1; }
echo "${FAKE_CULL_LABEL:-0.2.1+abc1234}"
EOF
cat >"$B/sudo" <<'EOF'
#!/bin/sh
[ -n "${FAKE_SUDO_OK:-}" ] || { echo "sudo: a password is required" >&2; exit 1; }
[ "$1" = -n ] && shift
FAKE_DOCKER_FAIL= exec "$@"
EOF
chmod +x "$B"/*
cat >"$T/conf/site.conf" <<EOF
INST_NUM=99
LOCATION=test
DATA_ROOT=$T/data
STAGING_ROOT=$T/staging
UNIT_NO=1
SYNC_ENABLED=no
EOF
export ALLSKY_CONF_DIR="$T/conf" ALLSKY_SYSROOT="$R" PATH="$B:$REPO/tests/fake-bin:$PATH"
E="$REPO/bin/allsky-edge"
Y="$T/data/allsky99test-01/_station/site.yaml"
H="$T/data/allsky99test-01/_station/site_history"
nhist() { ls "$H" 2>/dev/null | wc -l | tr -d ' '; }

# ---- S1 first write ------------------------------------------------------------------------
"$E" site-info >/dev/null 2>&1
[ -f "$Y" ] && ok "S1 site.yaml written" || { bad "S1 site.yaml written"; echo "passed $pass, failed $fail"; exit 1; }
has "S1 pi_model"            '^  pi_model: "Raspberry Pi 4 Model B Rev 1.5"$'
has "S1 pi_revision"         '^  pi_revision: "d03115"$'
has "S1 pi_serial"           '^  pi_serial: "10000000a1b2c3d4"$'
has "S1 memory_mb"           '^  memory_mb: 7812$'
has "S1 os"                  '^  os: "Debian GNU/Linux 13 \(trixie\)"$'
has "S1 debian_version"      '^  debian_version: "13.2"$'
has "S1 firmware date + hash" '^  firmware: "Mar 17 2025 10:50:39 2bb2ae640f39"$'
has "S1 bootloader (first line only)" '^  bootloader: "2025/02/12 10:51:52"$'
has "S1 rpicam_apps"         '^  rpicam_apps: "v1.9.0"$'
has "S1 libcamera"           '^  libcamera: "v0.5.1\+rpt20250722"$'
has "S1 storage type sd"     '^    type: "sd"$'
has "S1 storage size"        '^    size_gb: 127.9$'
has "S1 SD name / manfid / date / serial" '^    name: "SN128"$'
has "S1 SD manufactured"     '^    manufactured: "01/2024"$'
has "S1 SD serial"           '^    serial: "0x8a3c11f2"$'
has "S1 installed packages only (rc skipped)" '^    rpi-connect: "2.16.0"$'
grep -q 'rpi-connect-lite' "$Y" && bad "S1 removed package listed" || ok "S1 removed package not listed"
has "S1 cull_version from image label" '^  cull_version: "0.2.1\+abc1234"$'
python3 - "$Y" <<'EOF' && ok "S1 system block has every documented key" || bad "S1 system keys"
import re, sys
keys = re.findall(r"^  (\w+):", open(sys.argv[1]).read().split("\nsystem:\n", 1)[1], re.M)
want = ["pi_model", "pi_revision", "pi_serial", "memory_mb", "os", "debian_version", "kernel", "arch", "firmware",
        "bootloader", "rpicam_apps", "libcamera", "python", "storage", "packages"]
assert keys == want, keys
EOF
eq0=$(nhist)

# ---- S2 nothing changed / no docker access ---------------------------------------------------
"$E" site-info >/dev/null 2>&1
[ "$(nhist)" = "$eq0" ] && ok "S2 same content: no history entry" || bad "S2 same content: no history entry"
FAKE_DOCKER_FAIL=1 "$E" site-info >/dev/null 2>&1
[ "$(nhist)" = "$eq0" ] && ok "S2 no docker access: cull_version kept, no history entry" || bad "S2 cull_version flipped"
has "S2 cull_version unchanged" '^  cull_version: "0.2.1\+abc1234"$'

# ---- S3 package upgrade -> history ------------------------------------------------------------
sleep 1
FAKE_RPICAM_PKG=1.9.1-1 FAKE_RPICAM_VERSION=v1.9.1 "$E" site-info >/dev/null 2>&1
[ "$(nhist)" = "$((eq0 + 1))" ] && ok "S3 upgrade: previous site.yaml kept in site_history" || bad "S3 history"
has "S3 new rpicam version" '^  rpicam_apps: "v1.9.1"$'

# ---- S3b shell without the docker group, sudo credentials cached (right after update) ---------
FAKE_DOCKER_FAIL=1 FAKE_SUDO_OK=1 FAKE_CULL_LABEL=0.2.2+def5678 FAKE_RPICAM_PKG=1.9.1-1 FAKE_RPICAM_VERSION=v1.9.1 \
  "$E" site-info >/dev/null 2>&1
has "S3b no docker group: cull_version read through sudo -n" '^  cull_version: "0.2.2\+def5678"$'

# ---- S4 daily cleanup refreshes site.yaml -----------------------------------------------------
rm -f "$Y"
"$E" cleanup >/dev/null 2>&1
[ -f "$Y" ] && ok "S4 cleanup rewrites site.yaml" || bad "S4 cleanup rewrites site.yaml"

# ---- S6 concurrent writers (monitor start + install.sh site-info) -----------------------------
rm -f "$Y"
for i in 1 2 3 4 5 6; do "$E" site-info >/dev/null 2>&1 & done; wait
n=$(grep -c '^revision_at:' "$Y")
[ "$n" = 1 ] && ok "S6 six writers at once: one revision_at" || bad "S6 revision_at x$n"
ls "$(dirname "$Y")"/site.yaml.*.new >/dev/null 2>&1 && bad "S6 temp files left" || ok "S6 no temp files left"

# ---- S5 nothing readable (not a Pi): still a valid file ---------------------------------------
export ALLSKY_SYSROOT="$T/empty" PATH="$REPO/tests/fake-bin:/usr/bin:/bin"
rm -rf "$T/data"
"$E" site-info >/dev/null 2>&1; rc=$?
[ $rc = 0 ] && ok "S5 site-info exits 0 without /proc, /sys, vcgencmd" || bad "S5 rc=$rc"
has "S5 unknown values are null" '^  pi_model: null$'

echo "passed $pass, failed $fail"
[ $fail -eq 0 ]
