"""One capture cycle (run by allsky-capture.timer).

Flow per camera:
  rpicam-still -> STAGING (outside the Syncthing folder)
  -> allsky-cull `frame` (Docker) classifies every staged DNG
  -> KEEP / UNCALIBRATED / ERROR / cull-off : move dng+preview into the synced folder
  -> BLACK / WHITE (calibrated camera only) : keep a thumbnail, delete dng+preview
  -> one row per frame appended to <day>/frames_YYYYMMDD.jsonl

Staging guarantees Syncthing never uploads a frame before it was classified.
Frames left in staging by an interrupted run are processed by the next run.
"""
import datetime as dt
import glob
import json
import os
import re
import shutil
import time

from . import version
from .config import CALIB_PATH, Config
from .util import DailyLog, append_jsonl, exp_suffix, iso, now_local, ntp_synced, run

NAME_RE = re.compile(r"^(\d{14})_(\d{4})$")
CULL_DELETE = ("BLACK", "WHITE")


def rpicam_cmd(cfg, n, us, out_preview, meta_path):
    cmd = ["rpicam-still", "-r", "-n", "--immediate", "--shutter", str(us),
           "--camera", str(cfg.getint(f"CAM{n}_RPICAM_INDEX", n - 1)),
           "--metadata", meta_path, "--metadata-format", "json", "-o", out_preview]
    if us >= 1_000_000:
        cmd[1:1] = ["-t", "0"]          # long exposures time out otherwise (historical fix)
    if cfg.get("PREVIEW_FORMAT") == "png":
        cmd += ["-e", "png"]
    gain = cfg.cam(n, "GAIN")
    if gain:
        cmd += ["--gain", str(gain)]
    awb = cfg.cam(n, "AWB")
    if awb:
        cmd += ["--awb", str(awb)]
    return cmd


def capture_camera(cfg, n, stamp, log):
    """Shoot every exposure class into staging. Returns list of failure rows."""
    stream = cfg.stream(n)
    ext = cfg.get("PREVIEW_FORMAT")
    gap = cfg.getint("EXPOSURE_GAP_S", 2)
    failures = []
    for i, (cls, us) in enumerate(cfg.exposures(n)):
        if i:
            time.sleep(gap)
        sdir = os.path.join(cfg.get("STAGING_ROOT"), stream, cls)
        os.makedirs(sdir, exist_ok=True)
        base = f"{stamp}_{exp_suffix(us)}"
        preview = os.path.join(sdir, f"{base}.{ext}")
        meta = os.path.join(sdir, f"{base}.meta.json")
        with open(os.path.join(sdir, f"{base}.set.json"), "w") as fp:
            json.dump({"exposure_us_set": us, "gain_set": cfg.cam(n, "GAIN"),
                       "awb_set": cfg.cam(n, "AWB"), "preview_format": ext}, fp)
        log("INFO", "CAMERA", f"Starting exposure {cls}: {us}us")
        rc, _out, err = run(rpicam_cmd(cfg, n, us, preview, meta), timeout=int(us / 1e6 * 3) + 90)
        dng = os.path.join(sdir, f"{base}.dng")
        if rc == 0 and os.path.exists(dng):
            log("INFO", "CAMERA", f"Exposure {cls} saved successfully.")
        else:
            msg = (err.strip().splitlines() or ["?"])[-1][:200]
            log("ERROR", "CAMERA", f"Exposure {cls} failed (rc={rc}): {msg}")
            failures.append(dict(cls=cls, base=base, us=us, rc=rc, err=msg))
            for p in glob.glob(os.path.join(sdir, base + ".*")):
                os.remove(p)
    return failures


def cull_staged(cfg, stream, dngs, log):
    """Classify staged DNGs with allsky-cull in Docker -> {dng_path: result}."""
    if not dngs:
        return {}
    if not cfg.getbool("CULL_ENABLED"):
        return {d: {"label": "SKIPPED"} for d in dngs}
    staging = os.path.join(cfg.get("STAGING_ROOT"), stream)
    calib_dir = os.path.dirname(CALIB_PATH)
    os.makedirs(calib_dir, exist_ok=True)
    if not os.path.exists(CALIB_PATH):
        with open(CALIB_PATH, "w") as fp:
            fp.write("site,n,n_dark,read_noise,factor,thr_black\n")
    rel = ["/staging/" + os.path.relpath(d, staging).replace(os.sep, "/") for d in dngs]
    cmd = ["docker", "run", "--rm", "--network", "none",
           "--user", f"{os.getuid()}:{os.getgid()}",
           "-v", f"{staging}:/staging", "-v", f"{calib_dir}:/calib:ro",
           cfg.get("CULL_IMAGE"), "frame", *rel, "--site", stream,
           "--calib", "/calib/camera_calib.csv", "--thumb-dir", "/staging/_thumbs"]
    rc, out, err = run(cmd, timeout=300)
    results = {}
    for line in out.splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        host = os.path.join(staging, r["dng"][len("/staging/"):])
        if r.get("thumb"):
            r["thumb"] = os.path.join(staging, r["thumb"][len("/staging/"):])
        results[os.path.normpath(host)] = r
    if rc != 0 or len(results) < len(dngs):
        log("ERROR", "CULL", f"allsky-cull failed (rc={rc}): {(err.strip().splitlines() or ['?'])[-1][:200]}"
            " -> frames kept unclassified")
    for d in dngs:
        results.setdefault(os.path.normpath(d), {"label": "ERROR"})
    return results


def _load(path):
    try:
        with open(path) as fp:
            return json.load(fp)
    except (OSError, ValueError):
        return {}


def _move(src, dst_dir):
    os.makedirs(dst_dir, exist_ok=True)
    dst = os.path.join(dst_dir, os.path.basename(src))
    shutil.move(src, dst)
    return dst


def finalize(cfg, n, results, ntp, log):
    """Move/delete staged frames and append frames JSONL rows."""
    stream = cfg.stream(n)
    sdir_root = os.path.join(cfg.get("STAGING_ROOT"), stream)
    out_root = cfg.stream_dir(n)
    ver = version()
    counts = {}
    for dng, r in sorted(results.items()):
        cls = os.path.basename(os.path.dirname(dng))
        base = os.path.splitext(os.path.basename(dng))[0]
        m = NAME_RE.match(base)
        if not m:
            log("WARN", "CULL", f"Unexpected staged file name, left in staging: {dng}")
            continue
        ts = dt.datetime.strptime(m.group(1), "%Y%m%d%H%M%S").astimezone()
        day_dir = os.path.join(out_root, f"{ts:%Y%m}", f"{ts:%d}")
        img_dir = os.path.join(day_dir, "AllSkyImage", cls)
        sdir = os.path.dirname(dng)
        meta = _load(os.path.join(sdir, base + ".meta.json"))
        setv = _load(os.path.join(sdir, base + ".set.json"))
        previews = [p for p in glob.glob(os.path.join(sdir, base + ".*"))
                    if p.endswith((".jpg", ".png"))]
        label = r.get("label", "ERROR")
        culled = label in CULL_DELETE
        row = {
            "frame_id": f"{stream}/{base}",
            "camera_id": stream,
            "ts_local": iso(ts),
            "exposure_class": cls,
            "exposure_us_set": setv.get("exposure_us_set"),
            "exposure_us_actual": meta.get("ExposureTime"),
            "analogue_gain": meta.get("AnalogueGain"),
            "digital_gain": meta.get("DigitalGain"),
            "colour_gains": meta.get("ColourGains"),
            "sensor_temp_c": meta.get("SensorTemperature"),
            "lux": meta.get("Lux"),
            "gain_set": setv.get("gain_set"),
            "awb_set": setv.get("awb_set"),
            "dng_bytes": os.path.getsize(dng),
            "preview_bytes": sum(os.path.getsize(p) for p in previews),
            "preview_format": setv.get("preview_format") or (previews[0].rsplit(".", 1)[1] if previews else None),
            "cull_label": label,
            "cull_rule_label": r.get("rule_label"),
            "cull_p01": r.get("p01"), "cull_p99": r.get("p99"),
            "cull_std": r.get("std"), "cull_mean": r.get("mean"),
            "cull_thr_black": r.get("thr_black"),
            "raw_white_level": r.get("raw_white_level"),   # DNG WhiteLevel / BlackLevel (cull >= 0.2.1);
            "raw_black_level": r.get("raw_black_level"),   # cull_* statistics are on the 16-bit scale
            "culled": culled,
            "ntp_synced": ntp,
            "capture_status": "ok",
            "software_version": ver,
        }
        if culled:
            thumb = r.get("thumb")
            if thumb and os.path.exists(thumb):
                t = _move(thumb, os.path.join(day_dir, "AllSkyImage", "culled", cls))
                row["thumb_path"] = os.path.relpath(t, out_root).replace(os.sep, "/")
            for p in [dng] + previews:
                os.remove(p)
            row["dng_path"] = row["preview_path"] = None
        else:
            # preview first, dng last: the dng's arrival marks the frame as complete
            pv = [_move(p, img_dir) for p in previews]
            d = _move(dng, img_dir)
            row["dng_path"] = os.path.relpath(d, out_root).replace(os.sep, "/")
            row["preview_path"] = os.path.relpath(pv[0], out_root).replace(os.sep, "/") if pv else None
        for suffix in (".meta.json", ".set.json"):
            p = os.path.join(sdir, base + suffix)
            if os.path.exists(p):
                os.remove(p)
        append_jsonl(os.path.join(day_dir, f"frames_{ts:%Y%m%d}.jsonl"), row)
        counts[label] = counts.get(label, 0) + 1
    if counts:
        log("INFO", "CULL", "Frames: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
            + (" (BLACK/WHITE deleted before upload)" if any(k in CULL_DELETE for k in counts) else ""))
    # drop empty staging dirs (keep the root)
    for d in sorted(glob.glob(os.path.join(sdir_root, "**", ""), recursive=True), reverse=True):
        if os.path.normpath(d) != os.path.normpath(sdir_root):
            try:
                os.rmdir(d)
            except OSError:
                pass


def record_failures(cfg, n, failures, stamp, ntp):
    stream = cfg.stream(n)
    ts = dt.datetime.strptime(stamp, "%Y%m%d%H%M%S").astimezone()
    day_dir = os.path.join(cfg.stream_dir(n), f"{ts:%Y%m}", f"{ts:%d}")
    for f in failures:
        append_jsonl(os.path.join(day_dir, f"frames_{ts:%Y%m%d}.jsonl"), {
            "frame_id": f"{stream}/{f['base']}", "camera_id": stream, "ts_local": iso(ts),
            "exposure_class": f["cls"], "exposure_us_set": f["us"],
            "capture_status": "timeout" if f["rc"] == 124 else "error",
            "error": f["err"], "dng_path": None, "preview_path": None,
            "culled": False, "ntp_synced": ntp, "software_version": version(),
        })


def main(args=None):
    cfg = Config()
    errs = cfg.validate()
    if errs:
        print("config error: " + "; ".join(errs))
        return 2
    # one capture at a time (manual run vs. timer): wait for the camera
    import fcntl
    os.makedirs(cfg.get("STAGING_ROOT"), exist_ok=True)
    lock = open(os.path.join(cfg.get("STAGING_ROOT"), ".capture.lock"), "w")
    fcntl.flock(lock, fcntl.LOCK_EX)
    stamp = f"{now_local():%Y%m%d%H%M%S}"
    ntp = ntp_synced()
    echo = bool(args and getattr(args, "verbose", False))
    for n in cfg.cameras:
        stream = cfg.stream(n)
        log = DailyLog(cfg.stream_dir(n), echo=echo)
        log("INFO", "SYNC", f"Capture cycle {stamp} camera {n} -> {stream}")
        if ntp is False:
            log("WARN", "SYSTEM", "Clock not NTP-synchronized; timestamps may drift.")
        failures = capture_camera(cfg, n, stamp, log)
        record_failures(cfg, n, failures, stamp, ntp)
        staged = sorted(glob.glob(os.path.join(cfg.get("STAGING_ROOT"), stream, "*", "*.dng")))
        staged = [d for d in staged if os.path.basename(os.path.dirname(d)) != "_thumbs"]
        results = cull_staged(cfg, stream, staged, log)
        finalize(cfg, n, results, ntp, log)
        log("INFO", "SYNC", "Execution finished. Waiting for next schedule.")
    return 0
