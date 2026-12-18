"""Station metadata: _station/site.yaml (+ site_history/) and camera_calib.csv copy.

site.yaml is synced to the receiving server and is the source for the DB tables
sites / cameras / exposure_profiles / sensors / deployments.
When the content changes, the previous file is kept in _station/site_history/.
"""
import csv
import filecmp
import os
import platform
import re
import shutil

from . import REPO_DIR, version
from .config import CALIB_PATH, CONF_DIR, Config
from .monitor import sensor_list
from .util import iso, now_local, run


def _y(v):
    """Minimal YAML scalar."""
    if v is None or v == "":
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    s = str(v)   # strings are always quoted ("05" must stay "05")
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _num(v):
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def _dump(obj, ind=0):
    pad = "  " * ind
    lines = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, (dict, list)) and v:
                lines.append(f"{pad}{k}:")
                lines += _dump(v, ind + 1)
            else:
                lines.append(f"{pad}{k}: {_y(v) if not isinstance(v, (dict, list)) else ('{}' if isinstance(v, dict) else '[]')}")
    elif isinstance(obj, list):
        for item in obj:
            sub = _dump(item, ind + 1)
            first = sub[0].lstrip()
            lines.append(f"{pad}- {first}")
            lines += sub[1:]
    return lines


def detect_sensors():
    """{rpicam index: sensor model} from `rpicam-hello --list-cameras`."""
    rc, out, err = run(["rpicam-hello", "--list-cameras"], timeout=20)
    found = {}
    for m in re.finditer(r"^\s*(\d+)\s*:\s*(\S+)", out + err, re.M):
        found[int(m.group(1))] = m.group(2)
    return found


def lens_catalog():
    path = os.path.join(REPO_DIR, "config", "lens_models.csv")
    with open(path, newline="", encoding="utf-8") as fp:
        return list(csv.DictReader(fp))


def _previous(cfg, key):
    """A scalar from the current site.yaml (indented `key: "value"`), or None."""
    try:
        with open(os.path.join(cfg.station_dir(), "site.yaml"), encoding="utf-8") as fp:
            for line in fp:
                m = re.match(rf'^\s+{re.escape(key)}:\s*"(.*)"\s*$', line)
                if m:
                    return m.group(1)
    except OSError:
        pass
    return None


def cull_version(cfg):
    """Version label of the cull image. Without docker access (e.g. a shell that has not picked up
    the docker group yet) try `sudo -n` (works right after install.sh / update used sudo), then keep
    the previous value, so site.yaml does not flip back and forth."""
    cmd = ["docker", "image", "inspect", "-f",
           '{{index .Config.Labels "org.opencontainers.image.version"}}', cfg.get("CULL_IMAGE")]
    for pre in ([], ["sudo", "-n"]):
        rc, out, _ = run(pre + cmd, timeout=20)
        v = out.strip()
        if rc == 0 and v and v != "<no value>":
            return v
    return _previous(cfg, "cull_version") or cfg.get("CULL_IMAGE")


# ---- hardware / software inventory (site.yaml `system`) ----------------------------------
SYSROOT = os.environ.get("ALLSKY_SYSROOT", "/")      # tests point this at a fake /proc + /sys
PACKAGES = ("rpicam-apps*", "librpicam-app*", "libcamera0*", "libcamera-ipa", "raspi-firmware", "rpi-eeprom",
            "linux-image-rpi-*", "python3", "docker-ce", "syncthing", "rpi-connect*", "tailscale")


def _read(rel):
    try:
        with open(os.path.join(SYSROOT, rel), "rb") as fp:
            v = fp.read().replace(b"\x00", b"").decode("utf-8", "replace").strip()
        return v or None
    except OSError:
        return None


def _kv(text, key, sep=":"):
    for line in (text or "").splitlines():
        k, _, v = line.partition(sep)
        if k.strip() == key:
            return v.strip().strip('"') or None
    return None


def _storage(path):
    """Disk that holds `path` (the data root): type, size, model and identifiers from /sys/block."""
    rc, src, _ = run(["findmnt", "-n", "-o", "SOURCE", "--target", path], timeout=10)
    rc2, disk, _ = run(["lsblk", "-n", "-d", "-o", "PKNAME", src.strip()], timeout=10) if rc == 0 else (1, "", "")
    disk = disk.strip() or (os.path.basename(src.strip()) if rc == 0 else "")
    if not disk:
        return None
    dev = f"sys/block/{disk}/device"
    sectors = _read(f"sys/block/{disk}/size")
    out = {"device": disk,
           "size_gb": round(int(sectors) * 512 / 1e9, 1) if sectors and sectors.isdigit() else None}
    if disk.startswith("mmcblk"):
        out["type"] = (_read(f"{dev}/type") or "mmc").lower()            # sd / mmc (eMMC)
        out.update(name=_read(f"{dev}/name"), manfid=_read(f"{dev}/manfid"), oemid=_read(f"{dev}/oemid"),
                   manufactured=_read(f"{dev}/date"), serial=_read(f"{dev}/serial"))
    else:
        out["type"] = "nvme" if disk.startswith("nvme") else ("usb" if disk.startswith("sd") else "other")
        out.update(name=_read(f"{dev}/model"), vendor=_read(f"{dev}/vendor"), serial=_read(f"{dev}/serial"))
    try:
        st = os.statvfs(path)
        out["filesystem_gb"] = round(st.f_blocks * st.f_frsize / 1e9, 1)
    except OSError:
        out["filesystem_gb"] = None
    return out


def _packages():
    rc, out, _ = run(["dpkg-query", "-W", "-f", "${db:Status-Abbrev}|${Package}|${Version}\n", *PACKAGES],
                     timeout=20)        # rc 1 when some pattern matches nothing: still use the output
    pk = {}
    for line in out.splitlines():
        st, _, rest = line.partition("|")
        name, _, ver = rest.partition("|")
        if st.startswith("ii") and name:
            pk[name] = ver
    return dict(sorted(pk.items())) or None


def system_info(cfg):
    """Pi model, OS, kernel, firmware, camera stack, storage and package versions.

    Static between upgrades, so it only creates a site_history entry when something really changed."""
    cpuinfo = _read("proc/cpuinfo")
    meminfo = _read("proc/meminfo")
    osrel = _read("etc/os-release")
    mem_kb = (_kv(meminfo, "MemTotal") or "").split()
    _rc, cam, cam_err = run(["rpicam-still", "--version"], timeout=20)
    rc, fw, _ = run(["vcgencmd", "version"], timeout=10)
    fw_lines = [l.strip() for l in fw.strip().splitlines()] if rc == 0 else []
    fw_hash = next((l.split()[1] for l in fw_lines if l.startswith("version ")), None)
    rc, bl, _ = run(["vcgencmd", "bootloader_version"], timeout=10)
    return {
        "pi_model": _read("proc/device-tree/model") or _kv(cpuinfo, "Model"),
        "pi_revision": _kv(cpuinfo, "Revision"),
        "pi_serial": _read("proc/device-tree/serial-number") or _kv(cpuinfo, "Serial"),
        "memory_mb": int(mem_kb[0]) // 1024 if mem_kb and mem_kb[0].isdigit() else None,
        "os": _kv(osrel, "PRETTY_NAME", "="),
        "debian_version": _read("etc/debian_version"),
        "kernel": os.uname().release if hasattr(os, "uname") else None,
        "arch": os.uname().machine if hasattr(os, "uname") else None,
        "firmware": " ".join(x for x in (fw_lines[0] if fw_lines else None, fw_hash) if x) or None,
        "bootloader": (bl.strip().splitlines() or [None])[0] if rc == 0 else None,
        "rpicam_apps": (re.search(r"rpicam-apps build:\s*(\S+)", cam + cam_err) or [None, None])[1],
        "libcamera": (re.search(r"libcamera build:\s*(\S+)", cam + cam_err) or [None, None])[1],
        "python": platform.python_version(),
        "storage": _storage(cfg.get("DATA_ROOT")),
        "packages": _packages(),
    }


def build(cfg):
    sensors = detect_sensors()
    cams = []
    for n in cfg.cameras:
        idx = cfg.getint(f"CAM{n}_RPICAM_INDEX", n - 1)
        cams.append({
            "camera_id": cfg.stream(n),
            "unit_no": cfg.unit_no,
            "rpicam_index": idx,
            "sensor_model": sensors.get(idx),
            "lens_model": cfg.get(f"CAM{n}_LENS"),
            "installed_at": cfg.get(f"CAM{n}_INSTALLED_AT", cfg.get("INSTALLED_AT")),
            "orientation": cfg.get(f"CAM{n}_ORIENTATION"),
            "exposures": [{"exposure_class": c, "exposure_us": us,
                           "gain": cfg.cam(n, "GAIN"), "awb": cfg.cam(n, "AWB")}
                          for c, us in cfg.exposures(n)],
            "preview_format": cfg.get("PREVIEW_FORMAT"),
            "capture_interval_min": cfg.getint("CAPTURE_INTERVAL_MIN", 10),
        })
    return {
        "schema": 1,
        "site_id": cfg.site_id,
        "unit_id": cfg.stream(),
        "unit_no": cfg.unit_no,
        "inst_num": cfg.get("INST_NUM"),
        "location_code": cfg.get("LOCATION"),
        "name": cfg.get("SITE_NAME"),
        "latitude": _num(cfg.get("LATITUDE")),
        "longitude": _num(cfg.get("LONGITUDE")),
        "altitude_m": _num(cfg.get("ALTITUDE_M")),
        "timezone": cfg.get("TIMEZONE"),
        "hostname": os.uname().nodename if hasattr(os, "uname") else None,
        "installed_at": cfg.get("INSTALLED_AT"),
        "buffer_days": cfg.getint("BUFFER_DAYS", 7),
        "cull_enabled": cfg.getbool("CULL_ENABLED"),
        "use_tailscale": cfg.getbool("USE_TAILSCALE"),
        "cameras": cams,
        "sensors": sensor_list(cfg),
        "software": {"edge_version": version(), "cull_version": cull_version(cfg)},
        "system": system_info(cfg),
    }


def write_site_yaml(cfg, verbose=True):
    """Serialised: install.sh / update run site-info right after restarting the monitor, which also
    writes site.yaml at start (two writers once produced a file with revision_at twice)."""
    import fcntl
    os.makedirs(CONF_DIR, exist_ok=True)
    with open(os.path.join(CONF_DIR, "site-yaml.lock"), "w") as lock:   # not in the synced folder
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _write_site_yaml(cfg, verbose)


def _write_site_yaml(cfg, verbose):
    sdir = cfg.station_dir()
    os.makedirs(sdir, exist_ok=True)
    path = os.path.join(sdir, "site.yaml")
    tmp = f"{path}.{os.getpid()}.new"
    body = "\n".join(_dump(build(cfg))) + "\n"
    with open(tmp, "w", encoding="utf-8") as fp:
        fp.write("# Generated by allsky-edge (allsky-edge site-info). Edit site.conf, not this file.\n")
        fp.write(body)
    old_body = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fp:
            old_body = "".join(l for l in fp if not l.startswith(("#", "revision_at:")))
    if old_body == body:
        os.remove(tmp)
        if verbose:
            print(f"site.yaml unchanged: {path}")
    else:
        stamp = now_local()
        with open(tmp, "a", encoding="utf-8") as fp:
            fp.write(f"revision_at: {_y(iso(stamp))}\n")
        if os.path.exists(path):
            hist = os.path.join(sdir, "site_history")
            os.makedirs(hist, exist_ok=True)
            shutil.copy2(path, os.path.join(hist, f"site_{stamp:%Y%m%d%H%M%S}.yaml"))
        os.replace(tmp, path)
        if verbose:
            print(f"site.yaml written: {path}")
    # calibration table travels with the data too (DB: cull_calibrations)
    if os.path.exists(CALIB_PATH):
        dst = os.path.join(sdir, "camera_calib.csv")
        if not os.path.exists(dst) or not filecmp.cmp(CALIB_PATH, dst, shallow=False):
            shutil.copy2(CALIB_PATH, dst)
    return path


def main(args=None):
    write_site_yaml(Config())
    return 0
