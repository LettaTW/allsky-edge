"""Edge-side Syncthing setup via REST (used by install.sh; idempotent).

- add / update the receiving-server device (optional fixed address, e.g. its Tailscale IP)
- for every stream: create a sendonly folder (id = stream name) or reuse an
  existing folder with the same path (legacy stations), and share it with the server
- print this device's ID

The server side accepts the device and folders (see docs/INSTALL.zh-TW.md).
"""
import argparse
import json
import os
import sys
import time
import urllib.request

from .config import Config
from .monitor import Syncthing


class API(Syncthing):
    def call(self, method, path, body=None):
        if not self.key:
            self._discover()
        if not self.key:
            raise RuntimeError("Syncthing API not reachable (is syncthing running as this user?)")
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.addr + path, data=data, method=method,
                                     headers={"X-API-Key": self.key, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as r:
            txt = r.read().decode()
            return json.loads(txt) if txt.strip() else None


def wait_api(api, timeout=90):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            return api.call("GET", "/rest/system/status")
        except Exception:
            api.key = None
            time.sleep(3)
    raise RuntimeError("Syncthing API did not come up")


def main(argv=None):
    p = argparse.ArgumentParser(prog="allsky-edge-stsetup")
    p.add_argument("--print-id", action="store_true", help="only print this device ID")
    a = p.parse_args(argv)
    cfg = Config()
    api = API()
    status = wait_api(api)
    my_id = status["myID"]
    if a.print_id:
        print(my_id)
        return 0
    srv = cfg.get("SERVER_DEVICE_ID")
    if not srv:
        print("SERVER_DEVICE_ID empty - skipping pairing. Device ID:", my_id)
        return 1
    addrs = [cfg.get("SERVER_ADDRESS"), "dynamic"] if cfg.get("SERVER_ADDRESS") else ["dynamic"]

    devices = {d["deviceID"]: d for d in api.call("GET", "/rest/config/devices")}
    if srv in devices:
        api.call("PATCH", f"/rest/config/devices/{srv}", {"addresses": addrs})
        print(f"server device present; addresses={addrs}")
    else:
        dev = api.call("GET", "/rest/config/defaults/device")
        dev.update(deviceID=srv, name=cfg.get("SERVER_NAME", "allsky-server"), addresses=addrs)
        api.call("PUT", f"/rest/config/devices/{srv}", dev)
        print(f"server device added; addresses={addrs}")

    folders = api.call("GET", "/rest/config/folders")
    for n in cfg.cameras:
        stream, path = cfg.stream(n), cfg.stream_dir(n)
        try:
            os.makedirs(path, exist_ok=True)
        except OSError:
            pass   # Syncthing creates it; never abort pairing for this
        hit =next((f for f in folders if os.path.normpath(os.path.expanduser(f["path"]))
                    == os.path.normpath(path)), None)
        if hit:
            ids = {d["deviceID"] for d in hit["devices"]}
            if srv not in ids:
                hit["devices"].append({"deviceID": srv, "introducedBy": "", "encryptionPassword": ""})
                api.call("PATCH", f"/rest/config/folders/{hit['id']}", {"devices": hit["devices"]})
            if hit.get("paused"):
                print(f"  ! folder {hit['id']} is PAUSED")
            print(f"folder reused: id={hit['id']} label={hit.get('label')} type={hit.get('type')} path={path}")
        else:
            f = api.call("GET", "/rest/config/defaults/folder")
            f.update(id=stream, label=stream, path=path, type="sendonly",
                     devices=[{"deviceID": my_id, "introducedBy": "", "encryptionPassword": ""},
                              {"deviceID": srv, "introducedBy": "", "encryptionPassword": ""}],
                     rescanIntervalS=3600, fsWatcherEnabled=True)
            api.call("PUT", f"/rest/config/folders/{stream}", f)
            print(f"folder created: id={stream} type=sendonly path={path}")
    print(f"MY_DEVICE_ID={my_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
