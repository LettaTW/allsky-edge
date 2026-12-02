"""site.conf loader (shell-compatible KEY=VALUE, also sourced by install.sh).

Location: $ALLSKY_CONF or ~/.config/allsky-edge/site.conf
"""
import os
import shlex

CONF_DIR = os.environ.get("ALLSKY_CONF_DIR", os.path.expanduser("~/.config/allsky-edge"))
CONF_PATH = os.environ.get("ALLSKY_CONF", os.path.join(CONF_DIR, "site.conf"))
CALIB_PATH = os.path.join(CONF_DIR, "camera_calib.csv")

DEFAULTS = {
    "INST_NUM": "",
    "LOCATION": "",
    "SITE_NAME": "",
    "LATITUDE": "",
    "LONGITUDE": "",
    "ALTITUDE_M": "",
    "TIMEZONE": "Asia/Taipei",
    "DATA_ROOT": os.path.expanduser("~"),
    "STAGING_ROOT": os.path.expanduser("~/.allsky-staging"),
    # One unit = one Pi + one camera. unit_id = <site_id>-<UNIT_NO:02d>, e.g. allsky05abcd-01;
    # used as hostname, data folder, Syncthing folder ID and camera_id.
    # UNIT_NO increases when the unit at a location is replaced or another unit is added.
    "UNIT_NO": "1",
    "LEGACY_NAMING": "no",          # yes = data folder is <site_id> without -NN (stations before 2026)
    "CAMERAS": "1",                 # internal: always the single camera of this unit
    # Exposure classes, in capture order: "<class>:<microseconds> ..."
    "EXPOSURES": "S:200 L:8000000",
    "GAIN": "",                     # empty = rpicam auto (historical behaviour)
    "AWB": "",                      # empty = rpicam auto (historical behaviour)
    "PREVIEW_FORMAT": "jpg",        # jpg | png
    "CAPTURE_INTERVAL_MIN": "10",
    "EXPOSURE_GAP_S": "2",
    "BUFFER_DAYS": "7",             # days kept on the Pi; 0 = never delete (use when not syncing)
    "CULL_ENABLED": "yes",
    "CULL_IMAGE": "ghcr.io/lettatw/allsky-cull:latest",
    "MONITOR_SYS_INTERVAL": "60",
    "MONITOR_CLOCK_INTERVAL": "300",
    "MONITOR_SYNC_INTERVAL": "300",
    "DISK_WARN_PCT": "90",
    "SYNC_ENABLED": "yes",          # send data to a receiving server with Syncthing
    "SERVER_NAME": "allsky-server",
    "SERVER_DEVICE_ID": "",
    "SERVER_ADDRESS": "",           # e.g. tcp://<tailscale-ip>:22000 ; empty = dynamic
    "USE_TAILSCALE": "no",
}

# pre-0.2 key names still accepted
LEGACY_KEYS = {"CIA_DEVICE_ID": "SERVER_DEVICE_ID", "CIA_ADDRESS": "SERVER_ADDRESS"}


def parse_conf(path):
    conf = {}
    if not os.path.exists(path):
        return conf
    with open(path, encoding="utf-8") as fp:
        for line in fp:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            if key.startswith("export "):
                key = key[7:].strip()
            try:
                parts = shlex.split(val, comments=True)
                val = " ".join(parts) if parts else ""
            except ValueError:
                val = val.strip().strip('"').strip("'")
            conf[key] = val
    return conf


class Config:
    def __init__(self, path=CONF_PATH):
        self.path = path
        self.raw = dict(DEFAULTS)
        conf = parse_conf(path)
        for old, new in LEGACY_KEYS.items():
            if conf.get(old) and not conf.get(new):
                conf[new] = conf[old]
        self.raw.update(conf)

    def get(self, key, default=None):
        v = self.raw.get(key, default)
        return v if v not in (None, "") else default

    def getint(self, key, default=0):
        try:
            return int(float(self.get(key, default)))
        except (TypeError, ValueError):
            return default

    def getbool(self, key):
        return str(self.get(key, "no")).lower() in ("1", "yes", "true", "on")

    def cam(self, n, key, default=None):
        """Per-camera override: CAM<n>_<KEY> falls back to <KEY>."""
        return self.get(f"CAM{n}_{key}", self.get(key, default))

    # ---- naming ----
    @property
    def site_id(self):
        return f"allsky{self.get('INST_NUM', '')}{self.get('LOCATION', '')}"

    @property
    def cameras(self):
        return [1]          # one unit = one Pi + one camera

    @property
    def unit_no(self):
        return self.getint("UNIT_NO", 1)

    @property
    def unit_id(self):
        """<site_id>-NN: hostname = data folder = Syncthing folder ID = camera_id."""
        return f"{self.site_id}-{self.unit_no:02d}"

    def stream(self, n=1):
        """Data folder name (= camera_id = Syncthing folder dir name)."""
        if self.getbool("LEGACY_NAMING"):
            return self.site_id
        return self.unit_id

    @property
    def station_stream(self):
        return self.stream(self.cameras[0])

    def stream_dir(self, n):
        return os.path.join(self.get("DATA_ROOT"), self.stream(n))

    def station_dir(self):
        return os.path.join(self.get("DATA_ROOT"), self.station_stream, "_station")

    def exposures(self, n):
        out = []
        for tok in str(self.cam(n, "EXPOSURES")).split():
            cls, _, us = tok.partition(":")
            out.append((cls, int(us)))
        return out

    def validate(self):
        errs = []
        if not self.get("INST_NUM") or not self.get("LOCATION"):
            errs.append("INST_NUM / LOCATION not set (run install.sh)")
        if self.get("PREVIEW_FORMAT") not in ("jpg", "png"):
            errs.append("PREVIEW_FORMAT must be jpg or png")
        try:
            for n in self.cameras:
                if not self.exposures(n):
                    errs.append(f"camera {n}: EXPOSURES empty")
        except ValueError:
            errs.append("EXPOSURES malformed, expected e.g. 'S:200 L:8000000'")
        return errs
