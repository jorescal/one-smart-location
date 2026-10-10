#!/usr/bin/env python3
"""Manage the MAC watchlist in Firestore.

  pip install google-cloud-firestore && gcloud auth application-default login
  python3 tools/watchlist.py add 00:00:5e:00:53:01 "Jorge phone" [--site "ONC HQ" --site "Quinta JoTe"]
  python3 tools/watchlist.py disable 00:00:5e:00:53:01
  python3 tools/watchlist.py list
  python3 tools/watchlist.py status          # who is present right now

Only register devices whose owners agreed to be tracked (yours, staff with consent,
company assets). Phones must use a fixed MAC on your SSID ("Private Wi-Fi address"
off on iOS, "Use device MAC" on Android) or the watchlist will not match.
"""
import argparse
import os
import sys

from google.cloud import firestore

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "functions"))
from core import normalize_mac  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("cmd", choices=["add", "disable", "list", "status"])
p.add_argument("mac", nargs="?")
p.add_argument("label", nargs="?")
p.add_argument("--site", action="append", help="limit alerts to these site name(s); default all sites")
p.add_argument("--project", default=os.environ.get("PROJECT"))
a = p.parse_args()
db = firestore.Client(project=a.project)

if a.cmd in ("add", "disable"):
    mac = normalize_mac(a.mac)
    if not mac:
        sys.exit("invalid MAC")
    ref = db.collection("watchlist").document(mac)
    if a.cmd == "add":
        ref.set({"label": a.label or mac, "enabled": True, "sites": a.site or []}, merge=True)
    else:
        ref.set({"enabled": False}, merge=True)
    print(a.cmd, mac)
elif a.cmd == "list":
    for d in db.collection("watchlist").stream():
        x = d.to_dict()
        print(f"{d.id}  {'on ' if x.get('enabled') else 'off'}  {x.get('label')}  {x.get('sites') or 'all sites'}")
else:
    for d in db.collection("presence").stream():
        x = d.to_dict()
        print(f"{x.get('state'):8} {x.get('label') or x.get('mac'):20} {x.get('site')}  last seen {x.get('lastSeen')}")
