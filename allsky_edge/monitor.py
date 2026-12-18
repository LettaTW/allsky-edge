"""Station monitor (long-running, allsky-monitor.service).

Each sensor has its own interval. Readings go to
  <station stream>/_station/telemetry/telemetry_YYYYMMDD.jsonl
one JSON object per measurement (long format):
  {"ts", "sensor_id", "metric", "value", "unit", "tag"}

Sensors implemented: sys (system), clock (NTP), sync (Syncthing / network / Tailscale).
New sensors: add a reader returning [(metric, value, unit, tag)] and register it in SENSORS.
"""
import json
import os
import re
import shutil
import time
import urllib.request

from .config import Config
from .util import DailyLog, append_jsonl, iso, now_local, ntp_synced, run


# ---------------- readers ----------------
def read_sys(cfg):
    out = []
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as fp:
            out.append(("cpu_temp_c", round(int(fp.read()) / 1000, 1), "degC", None))
    except (OSError, ValueError):
        pass
    try:
        l1, l5, l15 = os.getloadavg()
        out += [("load1", round(l1, 2), "", None), ("load5", round(l5, 2), "", None),
                ("load15", round(l15, 2), "", None)]
    except OSError:
        pass
    try:
        mem = {}
        with open("/proc/meminfo") as fp:
            for line in fp:
                k, v = line.split(":", 1)
                mem[k] = int(v.split()[0])
        out.append(("mem_used_pct", round(100 * (1 - mem["MemAvailable"] / mem["MemTotal"]), 1), "%", None))
    except (OSError, KeyError, ValueError):
        pass
    try:
        du = shutil.disk_usage(cfg.get("DATA_ROOT"))
        out.append(("disk_used_pct", round(100 * du.used / du.total, 1), "%", None))
        out.append(("disk_free_gb", round(du.free / 1e9, 2), "GB", None))
    except OSError:
        pass
    try:
        with open("/proc/uptime") as fp:
            out.append(("uptime_s", int(float(fp.read().split()[0])), "s", None))
    except (OSError, ValueError):
        pass
    rc, txt, _ = run(["vcgencmd", "get_throttled"], timeout=5)   # Pi under-voltage / throttling flags
    if rc == 0 and "=" in txt:
        try:
            out.append(("throttled_flags", int(txt.strip().split("=")[1], 16), "bitmask", None))
        except ValueError:
            pass
    return out


def read_clock(cfg):
    out = []
    s = ntp_synced()
    if s is not None:
        out.append(("ntp_synced", 1 if s else 0, "bool", None))
    rc, txt, _ = run(["timedatectl", "timesync-status"], timeout=10)
    if rc == 0:
        m = re.search(r"Offset:\s*([+-]?[\d.]+)(us|ms|s)", txt)
        if m:
            scale = {"us": 1e-3, "ms": 1.0, "s": 1e3}[m.group(2)]
            out.append(("ntp_offset_ms", round(float(m.group(1)) * scale, 3), "ms", None))
        m = re.search(r"Server:\s*(\S+)", txt)
        if m:
            out.append(("ntp_server_ok", 1, "bool", m.group(1)))
    return out


class Syncthing:
    def __init__(self):
        self.key = self.addr = None

    def _discover(self):
        if os.environ.get("ALLSKY_ST_URL") and os.environ.get("ALLSKY_ST_APIKEY"):   # tests / non-default setups
            self.addr, self.key = os.environ["ALLSKY_ST_URL"].rstrip("/"), os.environ["ALLSKY_ST_APIKEY"]
            return
        rc, key, _ = run(["syncthing", "cli", "config", "gui", "apikey", "get"], timeout=15)
        rc2, addr, _ = run(["syncthing", "cli", "config", "gui", "raw-address", "get"], timeout=15)
        if rc == 0 and rc2 == 0 and key.strip():
            self.key = key.strip()
            a = addr.strip() or "127.0.0.1:8384"
            self.addr = a if a.startswith("http") else "http://" + a

    def get(self, path):
        if not self.key:
            self._discover()
        if not self.key:
            return None
        req = urllib.request.Request(self.addr + path, headers={"X-API-Key": self.key})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.loads(r.read().decode())
        except Exception:
            self.key = None   # rediscover next time (key/address may have changed)
            return None


_ST = Syncthing()


def read_sync(cfg):
    out = []
    rc, txt, _ = run(["ip", "route", "show", "default"], timeout=5)
    out.append(("net_default_route", 1 if (rc == 0 and txt.strip()) else 0, "bool", None))
    srv = cfg.get("SERVER_DEVICE_ID") if cfg.getbool("SYNC_ENABLED") else None
    conns = _ST.get("/rest/system/connections") if cfg.getbool("SYNC_ENABLED") else None
    if not cfg.getbool("SYNC_ENABLED"):
        pass
    elif conns is None:
        out.append(("st_api_ok", 0, "bool", None))
    else:
        out.append(("st_api_ok", 1, "bool", None))
        if srv:
            c = conns.get("connections", {}).get(srv, {})
            out.append(("st_server_connected", 1 if c.get("connected") else 0, "bool", c.get("type") or None))
            stats = _ST.get("/rest/stats/device") or {}
            last = stats.get(srv, {}).get("lastSeen")
            if last and not last.startswith("1970"):
                try:
                    from datetime import datetime
                    t = datetime.fromisoformat(re.sub(r"(\.\d{6})\d*", r"\1", last.replace("Z", "+00:00")))
                    out.append(("st_server_last_seen_s", int(time.time() - t.timestamp()), "s", None))
                except ValueError:
                    pass

        cfgjs = _ST.get("/rest/config/folders") or []
        root = os.path.normpath(cfg.get("DATA_ROOT"))
        for f in cfgjs:
            if os.path.normpath(os.path.dirname(os.path.normpath(f.get("path", "")))) != root:
                continue
            label = f.get("label") or f.get("id")
            if srv:
                comp = _ST.get(f"/rest/db/completion?folder={f['id']}&device={srv}")
                if comp:
                    out.append(("st_completion_pct", round(comp.get("completion", 0), 2), "%", label))
                    out.append(("st_need_bytes", comp.get("needBytes", 0), "B", label))
            st = _ST.get(f"/rest/db/status?folder={f['id']}")
            if st:
                out.append(("st_local_bytes", st.get("localBytes", 0), "B", label))
                out.append(("st_errors", st.get("errors", 0) + st.get("pullErrors", 0), "", label))
    if shutil.which("tailscale"):
        rc, txt, _ = run(["tailscale", "status", "--json"], timeout=10)
        try:
            state = json.loads(txt).get("BackendState") if rc == 0 else None
        except ValueError:
            state = None
        out.append(("tailscale_up", 1 if state == "Running" else 0, "bool", state))
    return out


SENSORS = {
    # sensor suffix: (kind, reader, interval config key)
    "sys": ("system", read_sys, "MONITOR_SYS_INTERVAL"),
    "clock": ("clock", read_clock, "MONITOR_CLOCK_INTERVAL"),
    "sync": ("sync", read_sync, "MONITOR_SYNC_INTERVAL"),
}


def sensor_list(cfg):
    """Registry rows (also written to site.yaml)."""
    return [dict(sensor_id=f"{cfg.station_stream}.{k}", kind=kind, interval_s=cfg.getint(key, 60),
                 driver=f"allsky_edge.monitor.{reader.__name__}")
            for k, (kind, reader, key) in SENSORS.items()]


def sample_once(cfg, names=None, log=None):
    rows = []
    ts = now_local()
    tdir = os.path.join(cfg.station_dir(), "telemetry")
    for k, (_kind, reader, _key) in SENSORS.items():
        if names and k not in names:
            continue
        try:
            vals = reader(cfg)
        except Exception as e:  # a broken sensor must not stop the monitor
            if log:
                log("ERROR", "MONITOR", f"sensor {k} failed: {type(e).__name__}: {e}")
            continue
        for metric, value, unit, tag in vals:
            row = {"ts": iso(ts), "sensor_id": f"{cfg.station_stream}.{k}", "metric": metric,
                   "value": value, "unit": unit}
            if tag is not None:
                row["tag"] = tag
            try:
                append_jsonl(os.path.join(tdir, f"telemetry_{ts:%Y%m%d}.jsonl"), row)
            except OSError as e:   # e.g. disk full / permissions: keep monitoring
                if log:
                    log("ERROR", "MONITOR", f"cannot write telemetry: {e}")
                log = None          # report once per sample
            rows.append(row)
    return rows


def check_alerts(cfg, rows, log, state):
    """Mirror the old script's WARN lines into the daily log (rate-limited to 1/h per alert)."""
    now = time.time()

    def warn(key, msg):
        if now - state.get(key, 0) >= 3600:
            log("WARN", "MONITOR", msg)
            state[key] = now
    for r in rows:
        if r["metric"] == "disk_used_pct" and r["value"] >= cfg.getint("DISK_WARN_PCT", 90):
            warn("disk", f"Critical: Disk usage is over {cfg.getint('DISK_WARN_PCT', 90)}% "
                 f"({r['value']}%). Please check retention settings!")
        if r["metric"] == "ntp_synced" and r["value"] == 0:
            warn("ntp", "Clock is not NTP-synchronized.")
        if r["metric"] == "st_server_last_seen_s" and r["value"] > 6 * 3600:
            warn("server", f"Receiving server not seen for {r['value'] // 3600} h (Syncthing).")


def main(args=None):
    cfg = Config()
    log = DailyLog(os.path.join(cfg.get("DATA_ROOT"), cfg.station_stream),
                   echo=bool(args and getattr(args, "verbose", False)))
    if args and getattr(args, "once", False):
        rows = sample_once(cfg)
        for r in rows:
            print(json.dumps(r, ensure_ascii=False))
        return 0
    log("INFO", "MONITOR", "Monitor started: " + ", ".join(
        f"{s['sensor_id']}@{s['interval_s']}s" for s in sensor_list(cfg)))
    from .cleanup import refresh_site_yaml
    refresh_site_yaml(cfg, log)        # after boot / update: kernel, firmware, packages may have changed
    nxt = {k: 0.0 for k in SENSORS}
    alert_state = {}
    while True:
        now = time.monotonic()
        due = [k for k, t in nxt.items() if t <= now]
        if due:
            rows = sample_once(cfg, due, log)
            check_alerts(cfg, rows, log, alert_state)
            for k in due:
                nxt[k] = now + max(5, cfg.getint(SENSORS[k][2], 60))
        time.sleep(max(0.5, min(nxt.values()) - time.monotonic()))
