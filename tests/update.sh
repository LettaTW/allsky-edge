#!/usr/bin/env bash
# Tests for `allsky-edge update` (Linux; needs git + python3, no network, no Pi).
# A local bare repo stands in for GitHub; install.sh and docker are replaced by stubs.
#   tests/update.sh
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"; trap 'kill $(jobs -p) 2>/dev/null || true; rm -rf "$T"' EXIT
pass() { printf '  \033[32mPASS\033[0m %s\n' "$*"; }
fail() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; exit 1; }
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
G() { git -c init.defaultBranch=main "$@" >/dev/null 2>&1; }

# "GitHub" = bare repo built from the current working tree; the station = a clone of it
mkdir "$T/src"
tar -C "$REPO" --exclude=.git -cf - . | tar -C "$T/src" -xf -
G -C "$T/src" init; G -C "$T/src" add -A; G -C "$T/src" commit -m base
G clone --bare "$T/src" "$T/origin.git"
G clone "$T/origin.git" "$T/edge"
G clone "$T/origin.git" "$T/dev"
release() {  # release VERSION : publish a new version on "GitHub"
  echo "$1" > "$T/dev/VERSION"; G -C "$T/dev" commit -am "release $1"; G -C "$T/dev" push origin main
}

export ALLSKY_CONF_DIR="$T/conf"; mkdir -p "$ALLSKY_CONF_DIR"
cat > "$ALLSKY_CONF_DIR/site.conf" <<EOF
INST_NUM=99
LOCATION=test
DATA_ROOT=$T/data
STAGING_ROOT=$T/staging
CULL_IMAGE=example/allsky-cull:latest
EOF
mkdir -p "$T/bin"
cat > "$T/bin/docker" <<EOF
#!/bin/sh
[ -n "\${DOCKER_DENY:-}" ] && { echo "permission denied while trying to connect to the Docker daemon socket" >&2; exit 1; }
echo "\$@" >> "$T/docker.log"
EOF
cat > "$T/bin/sudo" <<EOF
#!/bin/sh
printf '%s\n' "\$*" >> "$T/sudo.log"; echo "sudo: a password is required" >&2; exit 1
EOF
chmod +x "$T/bin/sudo"
cat > "$T/install" <<EOF
#!/bin/sh
v=\$(cat VERSION); echo "\$v \$*" >> "$T/install.log"
[ "\$v" != "\${FAIL_ON_VERSION:-}" ]
EOF
chmod +x "$T/bin/docker" "$T/install"
export PATH="$T/bin:$PATH" ALLSKY_UPDATE_INSTALL="$T/install --non-interactive --skip-packages"
E="$T/edge/bin/allsky-edge"
cd "$T"    # python -m imports from the current directory first; stay out of the source tree
head_ver() { cat "$T/edge/VERSION"; }
LOGF() { cat "$T"/data/allsky99test-01/logs/allsky_*.log 2>/dev/null || true; }

echo "[1] --check when up to date"
"$E" update --check > "$T/out" && grep -q "Up to date" "$T/out" && pass "exit 0, up to date" || { cat "$T/out"; fail "up to date"; }

echo "[2] --check sees a new release, changes nothing"
BASE=$(head_ver); release 9.9.1
set +e; "$E" update --check > "$T/out"; rc=$?; set -e
[ $rc = 10 ] && grep -q "available : 9.9.1" "$T/out" && grep -q "release 9.9.1" "$T/out" && [ "$(head_ver)" = "$BASE" ] \
  && [ ! -f "$T/install.log" ] && pass "exit 10, shows version + commits" || { cat "$T/out"; fail "check ($rc)"; }

echo "[3] edited program file: refuse, change nothing"
echo "# local edit" >> "$T/edge/install.sh"
set +e; "$E" update --yes > "$T/out"; rc=$?; set -e
[ $rc = 1 ] && grep -q "were edited" "$T/out" && grep -q "install.sh" "$T/out" && [ "$(head_ver)" = "$BASE" ] \
  && pass "refused, lists the file" || { cat "$T/out"; fail "dirty ($rc)"; }
git -C "$T/edge" checkout -q -- install.sh

echo "[4] update: pull image, switch code, run install.sh, log"
"$E" update --yes > "$T/out" || { cat "$T/out"; fail "update failed"; }
[ "$(head_ver)" = 9.9.1 ] || fail "VERSION $(head_ver)"
[ "$(git -C "$T/edge" rev-parse HEAD)" = "$(git -C "$T/origin.git" rev-parse main)" ] || fail "HEAD"
[ "$(cat "$T/install.log")" = "9.9.1 --non-interactive --skip-packages" ] || fail "install.log: $(cat "$T/install.log")"
grep -q "pull -q example/allsky-cull:latest" "$T/docker.log" || fail "docker pull"
grep -q "Updated: $BASE+.* -> 9.9.1+" "$T/out" || { cat "$T/out"; fail "summary"; }
LOGF | grep -q "\[INFO\] \[UPDATE\] allsky-edge $BASE+.* -> 9.9.1+" || { LOGF; fail "station log"; }
"$E" version | grep -q '^9.9.1+' || fail "version"
pass "updated to 9.9.1, install.sh once, image pulled, station log written"

echo "[5] second run: nothing to do"
"$E" update --yes > "$T/out" && grep -q "Up to date" "$T/out" && [ "$(wc -l < "$T/install.log")" = 1 ] \
  && pass "no install.sh run" || fail "second run"

echo "[6] install.sh fails -> roll back to the previous version"
release 9.9.2
set +e; FAIL_ON_VERSION=9.9.2 "$E" update --yes > "$T/out"; rc=$?; set -e
[ $rc = 1 ] && [ "$(head_ver)" = 9.9.1 ] && grep -q "rolling back" "$T/out" || { cat "$T/out"; fail "rollback ($rc, $(head_ver))"; }
[ "$(tail -2 "$T/install.log" | cut -d' ' -f1 | tr '\n' ' ')" = "9.9.2 9.9.1 " ] || fail "install runs: $(cat "$T/install.log")"
LOGF | grep -q "\[ERROR\] \[UPDATE\] update to 9.9.2+.* failed .*rolled back" || { LOGF; fail "error log"; }
pass "back on 9.9.1, install.sh re-run, error logged"

echo "[7] a running capture: wait for it, or give up without changes"
mkdir -p "$T/staging"
python3 -c "import fcntl,sys,time;f=open(sys.argv[1],'w');fcntl.flock(f,fcntl.LOCK_EX);time.sleep(6)" "$T/staging/.capture.lock" &
sleep 1
set +e; "$E" update --yes --wait 2 > "$T/out"; rc=$?; set -e
[ $rc = 1 ] && grep -q "did not finish" "$T/out" && [ "$(head_ver)" = 9.9.1 ] || { cat "$T/out"; fail "timeout ($rc)"; }
pass "gave up after --wait, nothing changed"
"$E" update --yes --wait 30 > "$T/out" || { cat "$T/out"; fail "wait"; }
grep -q "waiting for it to finish" "$T/out" && [ "$(head_ver)" = 9.9.2 ] && pass "waited, then updated" || { cat "$T/out"; fail "wait"; }

echo "[8] local commit not on GitHub: refuse"
release 9.9.3
echo x > "$T/edge/LOCAL"; G -C "$T/edge" add LOCAL; G -C "$T/edge" commit -m local
set +e; "$E" update --yes > "$T/out"; rc=$?; set -e
[ $rc = 1 ] && grep -q "local commit(s) are not on" "$T/out" && [ "$(head_ver)" = 9.9.2 ] && pass "refused" || { cat "$T/out"; fail "diverged ($rc)"; }
G -C "$T/edge" reset --hard origin/main~1

echo "[9] update server unreachable: clear error"
G -C "$T/edge" remote set-url origin "$T/missing.git"
set +e; "$E" update --check > "$T/out"; rc=$?; set -e
[ $rc = 1 ] && grep -q "cannot reach the update server" "$T/out" && pass "exit 1" || { cat "$T/out"; fail "unreachable ($rc)"; }
G -C "$T/edge" remote set-url origin "$T/origin.git"

echo "[10] no docker group + sudo needs a password: update still applies, warns again at the end"
DOCKER_DENY=1 "$E" update --yes < /dev/null > "$T/out" || { cat "$T/out"; fail "update ($?)"; }
[ "$(head_ver)" = 9.9.3 ] || fail "VERSION $(head_ver)"
grep -q -- "-n docker pull -q example/allsky-cull:latest" "$T/sudo.log" || fail "sudo -n not tried: $(cat "$T/sudo.log" 2>/dev/null)"
tail -3 "$T/out" | grep -q "cull image was NOT updated (sudo: a password is required)" \
  && tail -1 "$T/out" | grep -q "sudo docker pull example/allsky-cull:latest" || { cat "$T/out"; fail "final warning"; }
LOGF | grep -q "\[WARN\] \[UPDATE\] cull image not updated" || { LOGF; fail "warn log"; }
pass "code updated, warning repeated after install.sh with the fix command, logged"

echo "all update tests passed"
