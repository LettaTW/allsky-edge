#!/usr/bin/env python3
"""Minimal fake of `syncthing cli` for tests/approve-unit.sh.

State lives in the JSON file $FAKE_ST_STATE:
  {"myID": ..., "devices": [...], "folders": [...], "connected": [deviceID, ...]}
Only the commands used by server/approve-unit.sh are implemented.
Every mutating command is appended to $FAKE_ST_STATE.log.
"""
import json, os, sys

path = os.environ["FAKE_ST_STATE"]
s = json.load(open(path))
a = sys.argv[1:]
if a and a[0] == "cli":
    a = a[1:]


def save(cmd):
    json.dump(s, open(path, "w"), indent=1)
    with open(path + ".log", "a") as f:
        f.write(" ".join(cmd) + "\n")


def opt(name):
    return a[a.index(name) + 1]


def folder(fid):
    for f in s["folders"]:
        if f["id"] == fid:
            return f
    sys.exit(f"folder {fid} not found")


def device(did):
    for d in s["devices"]:
        if d["deviceID"] == did:
            return d
    sys.exit(f"device {did} not found")


if a == ["config", "dump-json"]:
    print(json.dumps({"devices": s["devices"], "folders": s["folders"]}))
elif a == ["show", "system"]:
    print(json.dumps({"myID": s["myID"]}))
elif a == ["show", "connections"]:
    print(json.dumps({"connections": {d: {"connected": True} for d in s.get("connected", [])}}))
elif a[:3] == ["show", "pending", "devices"] or a[:3] == ["show", "pending", "folders"]:
    print("{}")
elif a[:3] == ["config", "devices", "add"]:
    s["devices"].append({"deviceID": opt("--device-id"), "name": opt("--name"), "addresses": ["dynamic"]})
    save(a)
elif a[:2] == ["config", "devices"] and a[3:5] == ["addresses", "add"]:
    device(a[2])["addresses"].append(a[5])
    save(a)
elif a[:3] == ["config", "folders", "add"]:
    s["folders"].append({"id": opt("--id"), "label": opt("--label"), "path": opt("--path"),
                         "type": opt("--type"), "ignoreDelete": False, "paused": False,
                         "devices": [{"deviceID": s["myID"]}]})
    save(a)
elif a[:2] == ["config", "folders"] and a[3:5] == ["devices", "add"]:
    folder(a[2])["devices"].append({"deviceID": opt("--device-id")})
    save(a)
elif a[:2] == ["config", "folders"] and len(a) == 6 and a[4] == "set":
    key = {"ignore-delete": "ignoreDelete", "type": "type", "paused": "paused", "path": "path"}[a[3]]
    val = a[5]
    folder(a[2])[key] = {"true": True, "false": False}.get(val, val)
    save(a)
else:
    sys.exit("fake syncthing: unsupported: " + " ".join(a))
