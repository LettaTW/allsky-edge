#!/usr/bin/env bash
# allsky-edge installer for Raspberry Pi OS (64-bit, Bookworm or newer).
#
#   git clone https://github.com/LettaTW/allsky-edge.git ~/allsky-edge
#   cd ~/allsky-edge && ./install.sh
#
# Re-runnable: existing answers in ~/.config/allsky-edge/site.conf become the defaults.
# Options:
#   --non-interactive   use site.conf as-is (no questions)
#   --skip-packages     do not apt/docker/syncthing install (re-configure only)
set -euo pipefail

REPO="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
CONF_DIR="$HOME/.config/allsky-edge"
CONF="$CONF_DIR/site.conf"
NONINTERACTIVE=0
SKIP_PKG=0
for arg in "$@"; do
  case "$arg" in
    --non-interactive) NONINTERACTIVE=1 ;;
    --skip-packages)   SKIP_PKG=1 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg"; exit 2 ;;
  esac
done

c_info() { printf '\033[1;36m==> %s\033[0m\n' "$*"; }
c_warn() { printf '\033[1;33m[!] %s\033[0m\n' "$*"; }
c_err()  { printf '\033[1;31m[x] %s\033[0m\n' "$*" >&2; }

# ask VAR "question" "default"
ask() {
  local var=$1 q=$2 def=${3-} ans
  if [ "$NONINTERACTIVE" = 1 ]; then printf -v "$var" '%s' "$def"; return; fi
  read -r -p "$q [${def}]: " ans || true
  printf -v "$var" '%s' "${ans:-$def}"
}
ask_yn() {  # ask_yn VAR "question" yes|no
  local var=$1 q=$2 def=$3
  while true; do
    ask _YN "$q (yes/no)" "$def"
    case "${_YN,,}" in y|yes) printf -v "$var" yes; return ;; n|no) printf -v "$var" no; return ;; esac
  done
}

# ------------------------------------------------------------------ preflight
[ "$(id -u)" -ne 0 ] || { c_err "Run as the normal station user (not root); sudo is used when needed."; exit 1; }
[ "$(uname -m)" = "aarch64" ] || c_warn "Not aarch64 ($(uname -m)). Intended for 64-bit Raspberry Pi OS."
sudo -v

# ------------------------------------------------------------------ answers
mkdir -p "$CONF_DIR"
if [ -f "$CONF" ]; then
  c_info "Loading existing $CONF"
  # shellcheck disable=SC1090
  set -a; . "$CONF"; set +a
fi

c_info "Station identity"
ask INST_NUM   "Station number (2 digits, e.g. 05)" "${INST_NUM:-}"
ask LOCATION   "Location code (lowercase, e.g. ncyuls)" "${LOCATION:-}"
[ -n "$INST_NUM" ] && [ -n "$LOCATION" ] || { c_err "Station number and location code are required."; exit 1; }
SITE_ID="allsky${INST_NUM}${LOCATION}"
ask SITE_NAME  "Site name / description" "${SITE_NAME:-}"
ask LATITUDE   "Latitude  (decimal deg, N positive)" "${LATITUDE:-}"
ask LONGITUDE  "Longitude (decimal deg, E positive)" "${LONGITUDE:-}"
ask ALTITUDE_M "Altitude (m)" "${ALTITUDE_M:-}"
ask TIMEZONE   "Time zone" "${TIMEZONE:-Asia/Taipei}"
ask INSTALLED_AT "Install date (YYYY-MM-DD)" "${INSTALLED_AT:-$(date +%F)}"

c_info "Unit (one Pi + one camera)"
echo "    Unit number = the n-th AllSky unit at this location; increase it when the unit is replaced."
ask UNIT_NO "Unit number" "${UNIT_NO:-1}"
[[ "$UNIT_NO" =~ ^[0-9]+$ ]] || { c_err "Unit number must be a number."; exit 1; }
UNIT_ID="$(printf '%s-%02d' "$SITE_ID" "$((10#$UNIT_NO))")"
echo "    Unit ID: $UNIT_ID  (hostname = data folder = Syncthing folder ID)"

c_info "Storage"
ask DATA_ROOT "Data root (data folders live here)" "${DATA_ROOT:-$HOME}"
STAGING_ROOT="${STAGING_ROOT:-$HOME/.allsky-staging}"
if [ -z "${LEGACY_NAMING:-}" ]; then
  if [ -d "$DATA_ROOT/$SITE_ID" ]; then LEGACY_NAMING=yes; else LEGACY_NAMING=no; fi
fi
echo "    Data folder: '$UNIT_ID' (default) or '$SITE_ID' (no -NN, older stations only)."
ask_yn LEGACY_NAMING "Use the older folder name without -NN?" "$LEGACY_NAMING"
ask BUFFER_DAYS "Days of data kept on the Pi (0 = never delete)" "${BUFFER_DAYS:-7}"

c_info "Camera"
mapfile -t LENSES < <(tail -n +2 "$REPO/config/lens_models.csv" | cut -d, -f1)
CAM1_RPICAM_INDEX="${CAM1_RPICAM_INDEX:-0}"
echo "    Lens models:"; for i in "${!LENSES[@]}"; do echo "      $((i+1))) ${LENSES[$i]}"; done
ask pick "Lens (number or name)" "${CAM1_LENS:-${LENSES[0]}}"
if [[ "$pick" =~ ^[0-9]+$ ]] && [ "$pick" -ge 1 ] && [ "$pick" -le "${#LENSES[@]}" ]; then pick="${LENSES[$((pick-1))]}"; fi
CAM1_LENS="$pick"

c_info "Capture"
ask EXPOSURES "Exposure classes <class>:<us> in capture order" "${EXPOSURES:-S:200 L:8000000}"
ask GAIN "Analogue gain (empty = auto)" "${GAIN:-}"
ask AWB "White balance mode (empty = auto)" "${AWB:-}"
while true; do
  ask PREVIEW_FORMAT "Preview format (jpg/png)" "${PREVIEW_FORMAT:-jpg}"
  [[ "$PREVIEW_FORMAT" =~ ^(jpg|png)$ ]] && break
done
ask CAPTURE_INTERVAL_MIN "Capture interval (minutes, divides 60)" "${CAPTURE_INTERVAL_MIN:-10}"
ask_yn CULL_ENABLED "Delete all-black/all-white frames before upload (after calibration)?" "${CULL_ENABLED:-yes}"
CULL_IMAGE="${CULL_IMAGE:-ghcr.io/lettatw/allsky-cull:latest}"

c_info "Sync (Syncthing -> receiving server)"
SERVER_DEVICE_ID="${SERVER_DEVICE_ID:-${CIA_DEVICE_ID:-}}"   # pre-0.2 key names
SERVER_ADDRESS="${SERVER_ADDRESS:-${CIA_ADDRESS:-}}"
ask_yn SYNC_ENABLED "Send data to a receiving server with Syncthing?" "${SYNC_ENABLED:-yes}"
if [ "$SYNC_ENABLED" = yes ]; then
  ask SERVER_DEVICE_ID "Receiving server's Syncthing Device ID" "${SERVER_DEVICE_ID:-}"
  ask SERVER_NAME "Receiving server name (label only)" "${SERVER_NAME:-allsky-server}"
  ask_yn USE_TAILSCALE "Reach the server through Tailscale (network blocks Syncthing)?" "${USE_TAILSCALE:-no}"
  if [ "$USE_TAILSCALE" = yes ]; then
    ask SRV_TS_IP "Receiving server's Tailscale IP" "$(echo "${SERVER_ADDRESS:-}" | sed -E 's#tcp://([^:]+):.*#\1#')"
    SERVER_ADDRESS="${SRV_TS_IP:+tcp://$SRV_TS_IP:22000}"
  else
    ask SERVER_ADDRESS "Server fixed address, e.g. tcp://host:22000 (empty = automatic discovery)" "${SERVER_ADDRESS:-}"
  fi
else
  USE_TAILSCALE=no
  if [ "${BUFFER_DAYS:-7}" != 0 ]; then
    c_warn "Without sync, the Pi is the only copy. Retention is set to 0 (never delete)."
    BUFFER_DAYS=0
  fi
fi
ask_yn USE_PI_CONNECT "Set up Raspberry Pi Connect for remote access?" "${USE_PI_CONNECT:-yes}"

# ------------------------------------------------------------------ write site.conf
q() { printf '%q' "$1"; }
{
  echo "# allsky-edge site.conf - generated by install.sh on $(date '+%F %T'). See config/site.conf.example."
  for k in INST_NUM LOCATION SITE_NAME LATITUDE LONGITUDE ALTITUDE_M TIMEZONE INSTALLED_AT \
           UNIT_NO DATA_ROOT STAGING_ROOT LEGACY_NAMING BUFFER_DAYS; do echo "$k=$(q "${!k-}")"; done
  for k in RPICAM_INDEX LENS ORIENTATION; do
    v="CAM1_$k"
    if [ -n "${!v-}" ]; then echo "$v=$(q "${!v}")"; fi
  done
  for k in EXPOSURES GAIN AWB FOCUS_ARGS PREVIEW_FORMAT CAPTURE_INTERVAL_MIN EXPOSURE_GAP_S CULL_ENABLED CULL_IMAGE \
           MONITOR_SYS_INTERVAL MONITOR_CLOCK_INTERVAL MONITOR_SYNC_INTERVAL DISK_WARN_PCT \
           SYNC_ENABLED SERVER_NAME SERVER_DEVICE_ID SERVER_ADDRESS USE_TAILSCALE USE_PI_CONNECT; do
    if [ -n "${!k-}" ]; then echo "$k=$(q "${!k}")"; fi
  done
} > "$CONF.new"
[ -f "$CONF" ] && cp -p "$CONF" "$CONF.bak"
mv "$CONF.new" "$CONF"
chmod 600 "$CONF"

# hostname = unit ID (new-style units only)
# (never in --non-interactive mode: an update must not rename a running station)
if [ "$LEGACY_NAMING" = no ] && [ "$(hostname)" != "$UNIT_ID" ] && [ "$NONINTERACTIVE" = 1 ]; then
  c_warn "Hostname '$(hostname)' differs from unit ID '$UNIT_ID' (not changed in --non-interactive mode)."
elif [ "$LEGACY_NAMING" = no ] && [ "$(hostname)" != "$UNIT_ID" ]; then
  ask_yn SET_HOST "Change hostname '$(hostname)' to '$UNIT_ID'?" yes
  if [ "$SET_HOST" = yes ]; then
    OLD_HOST="$(hostname)"
    sudo hostnamectl set-hostname "$UNIT_ID"
    sudo sed -i "s/^127\.0\.1\.1\s.*/127.0.1.1\t$UNIT_ID/" /etc/hosts
    grep -q "^127\.0\.1\.1" /etc/hosts || echo -e "127.0.1.1\t$UNIT_ID" | sudo tee -a /etc/hosts >/dev/null
    c_info "Hostname: $OLD_HOST -> $UNIT_ID (reconnect with ssh $USER@$UNIT_ID.local)"
  fi
fi
c_info "Wrote $CONF"
PYTHONPATH="$REPO" python3 - <<'EOF'
from allsky_edge.config import Config
e = Config().validate()
if e:
    raise SystemExit("config error: " + "; ".join(e))
EOF

# ------------------------------------------------------------------ packages
if [ "$SKIP_PKG" = 0 ]; then
  c_info "Base packages"
  sudo apt-get update -y
  sudo apt-get install -y git python3 curl ca-certificates gnupg
  command -v rpicam-still >/dev/null || sudo apt-get install -y rpicam-apps || sudo apt-get install -y rpicam-apps-lite

  c_info "Time zone + NTP"
  sudo timedatectl set-timezone "$TIMEZONE"
  sudo timedatectl set-ntp true

  if ! command -v docker >/dev/null; then
    c_info "Docker"
    curl -fsSL https://get.docker.com | sudo sh
  fi
  sudo usermod -aG docker "$USER"

  if [ "$SYNC_ENABLED" = yes ] && ! command -v syncthing >/dev/null; then
    c_info "Syncthing"
    sudo mkdir -p /etc/apt/keyrings
    sudo curl -fsSL -o /etc/apt/keyrings/syncthing-archive-keyring.gpg https://syncthing.net/release-key.gpg
    echo "deb [signed-by=/etc/apt/keyrings/syncthing-archive-keyring.gpg] https://apt.syncthing.net/ syncthing stable" \
      | sudo tee /etc/apt/sources.list.d/syncthing.list >/dev/null
    sudo apt-get update -y && sudo apt-get install -y syncthing
  fi

  if [ "$USE_TAILSCALE" = yes ] && ! command -v tailscale >/dev/null; then
    c_info "Tailscale"
    curl -fsSL https://tailscale.com/install.sh | sudo sh
  fi
fi

# ------------------------------------------------------------------ culling image
if [ "$CULL_ENABLED" = yes ]; then
  c_info "allsky-cull image: $CULL_IMAGE"
  if ! sudo docker image inspect "$CULL_IMAGE" >/dev/null 2>&1; then
    if ! sudo docker pull "$CULL_IMAGE"; then
      c_warn "Pull failed; building from source."
      [ -d "$HOME/allsky-cull/.git" ] || git clone https://github.com/LettaTW/allsky-cull.git "$HOME/allsky-cull"
      git -C "$HOME/allsky-cull" pull --ff-only || true
      sudo docker build -t "$CULL_IMAGE" "$HOME/allsky-cull"
    fi
  fi
fi

# ------------------------------------------------------------------ syncthing service
sudo loginctl enable-linger "$USER" || true
MY_ID=""
if [ "$SYNC_ENABLED" = yes ]; then
c_info "Syncthing service"
if pgrep -u "$USER" -x syncthing >/dev/null; then
  echo "    syncthing already running for $USER"
else
  sudo systemctl enable --now "syncthing@$USER.service"
fi

if [ "$USE_TAILSCALE" = yes ]; then
  c_info "Tailscale login"
  if ! tailscale status >/dev/null 2>&1; then
    read -r -s -p "Tailscale auth key (empty = log in via URL): " TS_KEY || true; echo
    sudo tailscale up --hostname="$SITE_ID" ${TS_KEY:+--auth-key="$TS_KEY"}
    unset TS_KEY
  else
    echo "    tailscale already up"
  fi
fi

ST_OUT="$("$REPO/bin/allsky-edge" syncthing-setup 2>&1)" || c_warn "Syncthing setup incomplete"
echo "$ST_OUT" | sed 's/^/    /'
MY_ID="$(echo "$ST_OUT" | sed -n 's/^MY_DEVICE_ID=//p')"
[ -n "$MY_ID" ] || MY_ID="$("$REPO/bin/allsky-edge" syncthing-setup --print-id 2>/dev/null || true)"
fi
mkdir -p "$STAGING_ROOT"

# ------------------------------------------------------------------ Raspberry Pi Connect
if [ "$USE_PI_CONNECT" = yes ] && [ "$SKIP_PKG" = 0 ]; then
  c_info "Raspberry Pi Connect"
  if ! command -v rpi-connect >/dev/null; then
    if dpkg -s wayfire >/dev/null 2>&1 || dpkg -s labwc >/dev/null 2>&1; then
      sudo apt-get install -y rpi-connect
    else
      sudo apt-get install -y rpi-connect-lite
    fi
  fi
  rpi-connect on || true
  rpi-connect status 2>/dev/null | grep -qi "signed in: yes" || rpi-connect signin || c_warn "Sign in later: rpi-connect signin"
fi

# ------------------------------------------------------------------ old cron job
if crontab -l 2>/dev/null | grep -q 'allsky_capture_sync'; then
  c_info "Disabling legacy cron capture"
  crontab -l > "$CONF_DIR/crontab.bak.$(date +%Y%m%d%H%M%S)"
  crontab -l | grep -v 'allsky_capture_sync' | crontab -
fi

# ------------------------------------------------------------------ systemd units
c_info "systemd units"
chmod +x "$REPO/bin/"* "$REPO/install.sh"
for u in "$REPO"/systemd/*; do
  sed -e "s#@USER@#$USER#g" -e "s#@DIR@#$REPO#g" -e "s#@INTERVAL@#$CAPTURE_INTERVAL_MIN#g" "$u" \
    | sudo tee "/etc/systemd/system/$(basename "$u")" >/dev/null
done
sudo ln -sf "$REPO/bin/allsky-edge" /usr/local/bin/allsky-edge
sudo ln -sf "$REPO/bin/allsky-focus" /usr/local/bin/allsky-focus
sudo systemctl daemon-reload
sudo systemctl enable --now allsky-capture.timer allsky-cleanup.timer
sudo systemctl enable allsky-monitor.service
sudo systemctl restart allsky-monitor.service

# ------------------------------------------------------------------ site.yaml
sg docker -c "'$REPO/bin/allsky-edge' site-info" 2>/dev/null || "$REPO/bin/allsky-edge" site-info

# ------------------------------------------------------------------ summary
STREAMS="$(PYTHONPATH="$REPO" python3 -c 'from allsky_edge.config import Config;c=Config();print(" ".join(c.stream(n) for n in c.cameras))')"
cat <<EOF

=====================================================================
 allsky-edge installed for $SITE_ID
=====================================================================
 Sync          : $SYNC_ENABLED
 This device ID : ${MY_ID:-<sync off, or run: allsky-edge syncthing-setup --print-id>}
 Streams       : $STREAMS
 Next capture  : $(systemctl list-timers allsky-capture.timer --no-legend 2>/dev/null | awk '{print $1, $2, $3}')

 Sync on: accept this device and the stream folders on the receiving server
 (docs/INSTALL.zh-TW.md, "設定接收伺服器").

 Culling stays in MARK-ONLY mode until the camera is calibrated:
   after >= 2 nights:  allsky-edge calibrate
   or, known value:    allsky-edge set-thr --thr 150

 Check:  allsky-edge status
 Focus:  allsky-focus
 NOTE: log out and back in once so your shell picks up the docker group.
=====================================================================
EOF
