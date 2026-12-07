#!/usr/bin/env bash
# approve-unit.sh - run on the RECEIVING SERVER (not on the Pi).
#
# Accepts an allsky-edge unit into the server's Syncthing with the settings the
# data flow depends on, and checks existing unit folders:
#   - folder ID = label = unit name, path = <root>/<unit name>
#   - Receive Only  (the server never sends changes back to the Pi)
#   - Ignore Delete (the Pi's daily cleanup must not delete the server's copy)
#   - shared with exactly one device (one unit = one Pi)
#
# Works with Syncthing 1.x and 2.x. Needs python3.
set -euo pipefail

usage() { cat <<'EOF'
Usage:
  approve-unit.sh [options] <DEVICE_ID> <UNIT_NAME>   add a unit, or fix its folder settings
  approve-unit.sh --check [options] [UNIT_NAME...]     verify unit folders (read only)
  approve-unit.sh --pending [options]                  list devices/folders waiting for approval

Options:
  --root DIR       data root; the unit folder is DIR/<UNIT_NAME>
                   (default: $DATA_ROOT, else <home of the Syncthing user>/AllSkyData)
  --st-user USER   user that runs Syncthing (default: detected from the running process)
  --address ADDR   fixed address for the unit, e.g. tcp://100.64.0.5:22000 (default: dynamic)
  --dry-run        show what would change, change nothing
  -h, --help

--check without unit names checks every folder under the data root.
Run with sudo when Syncthing runs as another user.
EOF
}

MODE=add ROOT="${DATA_ROOT:-}" ST_USER="" ADDRESS="" DRY=0
ARGS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --check) MODE=check ;;
    --pending) MODE=pending ;;
    --root) ROOT="${2:?--root needs a value}"; shift ;;
    --st-user) ST_USER="${2:?--st-user needs a value}"; shift ;;
    --address) ADDRESS="${2:?--address needs a value}"; shift ;;
    --dry-run) DRY=1 ;;
    -h|--help) usage; exit 0 ;;
    -*) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
    *) ARGS+=("$1") ;;
  esac
  shift
done

die() { echo "ERROR: $*" >&2; exit 1; }
command -v python3 >/dev/null || die "python3 is required"

# ---- how to call the Syncthing CLI ------------------------------------------
ST_HOME=""
if [ -n "${ST_CLI:-}" ]; then                      # used by tests/approve-unit.sh
  read -r -a ST <<<"$ST_CLI"
else
  command -v syncthing >/dev/null || die "syncthing not found"
  if [ -z "$ST_USER" ]; then
    uid=$(ps -C syncthing -o uid= 2>/dev/null | head -1 | tr -d ' ')
    [ -n "$uid" ] || die "Syncthing is not running (or pass --st-user)"
    ST_USER=$(getent passwd "$uid" | cut -d: -f1)
  fi
  ST_HOME=$(getent passwd "$ST_USER" | cut -d: -f6)
  [ -n "$ST_HOME" ] || die "unknown user: $ST_USER"
  if [ "$(id -un)" = "$ST_USER" ]; then
    ST=(syncthing cli)
  else
    [ "$(id -u)" = 0 ] || die "Syncthing runs as '$ST_USER'; run this script with sudo"
    ST=(sudo -u "$ST_USER" env HOME="$ST_HOME" syncthing cli)
  fi
fi
[ -n "$ST_HOME" ] || ST_HOME="$HOME"
ROOT="${ROOT:-$ST_HOME/AllSkyData}"
ROOT="${ROOT%/}"

st() { "${ST[@]}" "$@"; }
change() {                     # print every change; skip it on --dry-run
  echo "  + syncthing cli $*"
  [ "$DRY" = 1 ] || st "$@" >/dev/null
}

# ---- check: one line per unit folder, exit 1 when something is wrong ---------
check() {
  python3 - "$(st config dump-json)" "$(st show connections)" "$(st show system)" \
            "$ROOT" "$ST_HOME" "$@" <<'EOF'
import json, os, sys
cfg, conns, system = (json.loads(a) for a in sys.argv[1:4])
root, home, units = sys.argv[4], sys.argv[5], sys.argv[6:]
me = system.get("myID")
conns = conns.get("connections", {})
names = {d["deviceID"]: d.get("name") or d["deviceID"][:7] for d in cfg["devices"]}
folders = {f["id"]: f for f in cfg["folders"]}
full = lambda p: os.path.normpath(home + p[1:] if p.startswith("~") else p)

# a unit is found by folder ID or by directory name (legacy folders have random IDs)
dirname = lambda f: os.path.basename(full(f["path"]))
if units:
    sel = [next((i for i, f in folders.items() if u in (i, dirname(f))), u) for u in units]
else:
    sel = sorted((i for i, f in folders.items() if full(f["path"]).startswith(root + "/")),
                 key=lambda i: dirname(folders[i]))
    if not sel:
        print(f"no folders under {root}"); sys.exit(0)

bad = 0
print(f'{"FOLDER":<34}{"TYPE":<13}{"IGN.DEL":<9}{"PAUSED":<8}{"DEVICE":<24}{"CONN":<6}RESULT')
for u in sel:
    f = folders.get(u)
    if f is None:
        print(f"{u:<34}{'-':<13}{'-':<9}{'-':<8}{'-':<24}{'-':<6}NG: folder not found"); bad += 1; continue
    name = dirname(f) if dirname(f) == u else f"{dirname(f)} [{u}]"
    devs = [d["deviceID"] for d in f["devices"] if d["deviceID"] != me]
    probs = []
    if f["type"] != "receiveonly":
        probs.append("type should be receiveonly")
    if not f.get("ignoreDelete"):
        probs.append("ignoreDelete should be true")
    if f.get("paused"):
        probs.append("paused")
    if len(devs) != 1:
        probs.append(f"shared with {len(devs)} devices (expected 1)")
    if os.path.dirname(full(f["path"])) != root:
        probs.append(f"path {f['path']} is not directly under {root}")
    dev = names.get(devs[0], devs[0][:7]) if devs else "-"
    conn = "yes" if devs and conns.get(devs[0], {}).get("connected") else "no"
    bad += bool(probs)
    print(f'{name:<34}{f["type"]:<13}{str(bool(f.get("ignoreDelete"))).lower():<9}'
          f'{str(bool(f.get("paused"))).lower():<8}{dev:<24}{conn:<6}{"NG: " + "; ".join(probs) if probs else "OK"}')
sys.exit(1 if bad else 0)
EOF
}

case "$MODE" in
  check)
    check "${ARGS[@]+"${ARGS[@]}"}"; exit $? ;;
  pending)
    echo "== devices waiting for approval";  st show pending devices || echo "(not available; use the web UI)"
    echo "== folders waiting for approval";  st show pending folders || echo "(not available; use the web UI)"
    exit 0 ;;
esac

# ---- add / fix one unit -------------------------------------------------------
[ ${#ARGS[@]} -eq 2 ] || { usage >&2; exit 2; }
EDGE=$(printf '%s' "${ARGS[0]}" | tr 'a-z' 'A-Z')
UNIT=${ARGS[1]}
[[ "$EDGE" =~ ^[A-Z2-7]{7}(-[A-Z2-7]{7}){7}$ ]] || die "not a Syncthing device ID: ${ARGS[0]}"
[[ "$UNIT" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || die "invalid unit name: $UNIT"
WANT="$ROOT/$UNIT"

# current state -> shell variables (values are shell-quoted)
eval "$(python3 - "$(st config dump-json)" "$(st show system)" "$EDGE" "$UNIT" "$ST_HOME" <<'EOF'
import json, os, shlex, sys
cfg, system = json.loads(sys.argv[1]), json.loads(sys.argv[2])
edge, unit, home = sys.argv[3:6]
me = system.get("myID")
dev = next((d for d in cfg["devices"] if d["deviceID"] == edge), None)
f = next((x for x in cfg["folders"] if x["id"] == unit), None)
others = [x["id"] for x in cfg["folders"] if x["id"] != unit and any(d["deviceID"] == edge for d in x["devices"])]
v = {
    "IS_SELF": int(edge == me),
    "DEV_EXISTS": int(dev is not None),
    "DEV_NAME": (dev or {}).get("name", ""),
    "DEV_ADDRS": " ".join((dev or {}).get("addresses", [])),
    "F_EXISTS": int(f is not None),
    "F_TYPE": (f or {}).get("type", ""),
    "F_IGNDEL": int(bool((f or {}).get("ignoreDelete"))),
    "F_PAUSED": int(bool((f or {}).get("paused"))),
    "F_PATH": os.path.normpath(home + f["path"][1:] if f and f["path"].startswith("~") else (f or {}).get("path", "") or "."),
    "F_HAS_EDGE": int(bool(f) and any(d["deviceID"] == edge for d in f["devices"])),
    "F_OTHER_DEVS": " ".join(d["deviceID"][:7] for d in (f or {}).get("devices", []) if d["deviceID"] not in (edge, me)),
    "EDGE_OTHER_FOLDERS": " ".join(others),
}
for k, val in v.items():
    print(f"{k}={shlex.quote(str(val))}")
EOF
)"

[ "$IS_SELF" = 0 ] || die "that is this server's own device ID; use the Pi's ID"
# refuse conflicts before changing anything
if [ "$F_EXISTS" = 1 ]; then
  [ "$F_PATH" = "$WANT" ] || die "folder $UNIT already exists at $F_PATH, not $WANT.
  Move it first (pause the folder, mv the directory, 'syncthing cli config folders $UNIT path set $WANT',
  unpause), or pass --root $(dirname "$F_PATH") if that root is intended."
  [ -z "$F_OTHER_DEVS" ] || die "folder $UNIT is shared with another device ($F_OTHER_DEVS).
  One unit = one Pi: a replaced Pi gets a new unit number (and a new folder)."
fi
echo "Unit $UNIT  (device ${EDGE:0:7}, folder $WANT)"
[ "$DRY" = 1 ] && echo "(dry run: nothing will be changed)"

# 1. device
if [ "$DEV_EXISTS" = 1 ]; then
  echo "- device already known as '$DEV_NAME'"
else
  echo "- add device"
  change config devices add --device-id "$EDGE" --name "$UNIT"
fi
if [ -n "$ADDRESS" ] && [[ " $DEV_ADDRS " != *" $ADDRESS "* ]]; then
  echo "- add fixed address $ADDRESS"
  change config devices "$EDGE" addresses add "$ADDRESS"
fi
[ -z "$EDGE_OTHER_FOLDERS" ] || echo "  note: this device also shares: $EDGE_OTHER_FOLDERS"

# 2. folder. Settings are applied before the device is attached, so nothing
#    syncs with the wrong settings.
if [ "$F_EXISTS" = 0 ]; then
  echo "- create folder (receive only, ignore delete)"
  change config folders add --id "$UNIT" --label "$UNIT" --path "$WANT" --type receiveonly
  change config folders "$UNIT" ignore-delete set true
  change config folders "$UNIT" devices add --device-id "$EDGE"
else
  echo "- folder exists; enforcing settings"
  # ignore-delete first: while the type changes, deletions must already be ignored
  [ "$F_IGNDEL" = 1 ] || change config folders "$UNIT" ignore-delete set true
  [ "$F_TYPE" = receiveonly ] || change config folders "$UNIT" type set receiveonly
  [ "$F_HAS_EDGE" = 1 ] || change config folders "$UNIT" devices add --device-id "$EDGE"
  [ "$F_PAUSED" = 0 ] || echo "  note: folder is paused; resume with: syncthing cli config folders $UNIT paused set false"
fi

[ "$DRY" = 1 ] && exit 0
echo
check "$UNIT"
