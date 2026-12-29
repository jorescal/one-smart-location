#!/usr/bin/env python3
"""Identify the devices currently in range at a site and profile their behaviour.

Run in Cloud Shell (project {{GCP_PROJECT_ID}}). Read-only: nothing is written.

  # 1) Who is in range right now (BigQuery only, hashed ids, no Meraki key needed)
  python3 tools/device_profile.py now --site "Site B" --minutes 15

  # 2) Real identity (MAC, name, OS, IP, SSID, usage) of clients seen in the last hour,
  #    joined to 30 days of behaviour from BigQuery
  MERAKI_API_KEY=... python3 tools/device_profile.py clients --site "Site B" --ap {{MAC_AP_3}}

  # 3) Full behaviour profile for specific MACs (from step 2)
  python3 tools/device_profile.py profile aa:bb:cc:dd:ee:ff 11:22:33:44:55:66 --days 30

Behaviour = first/last seen, days present, sightings, signal (avg/max dBm),
which AP heard it, visits/sessions (20-min gap rule, same as v_sessions),
typical hours of the day (America/Costa_Rica).
"""
import argparse
import hashlib
import hmac
import json
import os
import subprocess
import sys
import urllib.request



def normalize_mac(mac):  # identical to functions/core.normalize_mac (kept inline so this file runs standalone)
    if not mac:
        return None
    m = mac.strip().lower().replace("-", ":").replace(".", "")
    if ":" not in m and len(m) == 12:
        m = ":".join(m[i:i + 2] for i in range(0, 12, 2))
    parts = m.split(":")
    if len(parts) != 6 or not all(len(x) == 2 for x in parts):
        return None
    try:
        int(m.replace(":", ""), 16)
    except ValueError:
        return None
    return m

PROJECT = os.environ.get("PROJECT", "{{GCP_PROJECT_ID}}")
T = f"`{PROJECT}.location.sightings`"
TZ = "America/Costa_Rica"


def bq(sql, params=()):
    cmd = ["bq", f"--project_id={PROJECT}", "--format=prettyjson", "--quiet",
           "query", "--use_legacy_sql=false", "--max_rows=500"]
    cmd += [f"--parameter={p}" for p in params]
    out = subprocess.run(cmd + [sql], capture_output=True, text=True)
    if out.returncode:
        sys.exit(out.stderr or out.stdout)
    return json.loads(out.stdout or "[]")


def salt():
    return subprocess.run(["gcloud", "secrets", "versions", "access", "latest",
                           "--secret=osl-mac-salt", f"--project={PROJECT}"],
                          capture_output=True, text=True, check=True).stdout


def mac_hash(mac, s):  # identical to core.hash_mac
    return hmac.new(s.encode(), mac.encode(), hashlib.sha256).hexdigest()[:16]


def table(rows, cols):
    if not rows:
        print("  (no rows)")
        return
    w = {c: max(len(c), *(len(str(r.get(c, ""))) for r in rows)) for c in cols}
    print("  " + "  ".join(c.ljust(w[c]) for c in cols))
    for r in rows:
        print("  " + "  ".join(str(r.get(c, "") if r.get(c) is not None else "").ljust(w[c]) for c in cols))


def now(a):
    print(f"\n== In range at {a.site}, last {a.minutes} min (strongest first) ==")
    rows = bq(f"""
      SELECT mac_hash, ANY_VALUE(randomized) randomized, ANY_VALUE(watchlist) watchlist,
             ANY_VALUE(manufacturer) manufacturer, ANY_VALUE(os) os, ANY_VALUE(ssid) ssid,
             COUNT(*) sightings, ROUND(MAX(rssi_dbm)) max_dbm, ROUND(AVG(rssi_dbm)) avg_dbm,
             STRING_AGG(DISTINCT nearest_ap_mac) aps,
             FORMAT_TIMESTAMP('%H:%M', MAX(time), '{TZ}') last_seen
      FROM {T}
      WHERE site=@site AND time > TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL @m MINUTE)
      GROUP BY mac_hash ORDER BY max_dbm DESC LIMIT 40""",
              [f"site::{a.site}", f"m:INT64:{a.minutes}"])
    table(rows, ["mac_hash", "randomized", "watchlist", "manufacturer", "os", "ssid",
                 "sightings", "max_dbm", "avg_dbm", "aps", "last_seen"])
    print("\nTip: rows with randomized=false and a strong signal (> -70 dBm) are the stable,"
          "\nnearby devices. Profile one by hash:  python3 tools/device_profile.py profile --hash <mac_hash>")


def behaviour(hashes, days):
    p = [f'hashes:ARRAY<STRING>:{json.dumps(hashes)}', f"d:INT64:{days}"]
    print(f"\n== Summary, last {days} days ==")
    table(bq(f"""
      SELECT mac_hash, site, ANY_VALUE(manufacturer) manufacturer, ANY_VALUE(os) os,
             STRING_AGG(DISTINCT ssid) ssids, COUNT(*) sightings,
             COUNT(DISTINCT DATE(time,'{TZ}')) days_present,
             FORMAT_TIMESTAMP('%F %H:%M', MIN(time), '{TZ}') first_seen,
             FORMAT_TIMESTAMP('%F %H:%M', MAX(time), '{TZ}') last_seen,
             ROUND(AVG(rssi_dbm)) avg_dbm, ROUND(MAX(rssi_dbm)) max_dbm,
             STRING_AGG(DISTINCT nearest_ap_mac) aps
      FROM {T} WHERE mac_hash IN UNNEST(@hashes)
        AND time > TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL @d DAY)
      GROUP BY mac_hash, site ORDER BY mac_hash, site""", p),
          ["mac_hash", "site", "manufacturer", "os", "ssids", "sightings", "days_present",
           "first_seen", "last_seen", "avg_dbm", "max_dbm", "aps"])

    print("\n== Typical hours (sightings per local hour, all days) ==")
    table(bq(f"""
      SELECT mac_hash, site, STRING_AGG(FORMAT('%02d:%d', h, n), ' ' ORDER BY h) hours
      FROM (SELECT mac_hash, site, EXTRACT(HOUR FROM time AT TIME ZONE '{TZ}') h, COUNT(*) n
            FROM {T} WHERE mac_hash IN UNNEST(@hashes)
              AND time > TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL @d DAY)
            GROUP BY 1,2,3)
      GROUP BY 1,2""", p), ["mac_hash", "site", "hours"])

    print("\n== Visits / sessions (new session after a 20-min gap), latest 15 per device ==")
    table(bq(f"""
      WITH s AS (
        SELECT mac_hash, site, time, rssi_dbm,
               IF(TIMESTAMP_DIFF(time, LAG(time) OVER w, MINUTE) >= 20
                  OR LAG(time) OVER w IS NULL, 1, 0) new_s
        FROM {T} WHERE mac_hash IN UNNEST(@hashes) AND (rssi_dbm IS NULL OR rssi_dbm >= -85)  -- NULL = associated (v2 rssi 0)
          AND time > TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL @d DAY)
        WINDOW w AS (PARTITION BY mac_hash, site ORDER BY time)),
      g AS (SELECT *, SUM(new_s) OVER (PARTITION BY mac_hash, site ORDER BY time) sid FROM s),
      ss AS (SELECT mac_hash, site, sid, MIN(time) st, MAX(time) en, MAX(rssi_dbm) mx,
                     MAX(COALESCE(rssi_dbm, 0)) mxc, COUNTIF(rssi_dbm IS NULL) assoc FROM g GROUP BY 1,2,3)
      SELECT mac_hash, site, FORMAT_TIMESTAMP('%a %F %H:%M', st, '{TZ}') start,
             FORMAT_TIMESTAMP('%H:%M', en, '{TZ}') `end`,
             TIMESTAMP_DIFF(en, st, MINUTE) minutes, ROUND(mx) max_dbm,
             IF(mxc >= -80 AND TIMESTAMP_DIFF(en, st, MINUTE) >= 5, 'visit', 'passerby') kind,
             IF(assoc > 0, 'yes', 'no') on_wifi
      FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY mac_hash ORDER BY st DESC) rn FROM ss)
      WHERE rn <= 15 ORDER BY mac_hash, st DESC""", p),
          ["mac_hash", "site", "start", "end", "minutes", "max_dbm", "kind", "on_wifi"])


def meraki(path):
    req = urllib.request.Request("https://api.meraki.com/api/v1" + path, headers={
        "X-Cisco-Meraki-API-Key": os.environ["MERAKI_API_KEY"], "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def clients(a):
    if "MERAKI_API_KEY" not in os.environ:
        sys.exit("set MERAKI_API_KEY")
    ap = normalize_mac(a.ap)
    net = None
    for org in meraki("/organizations"):
        devs = meraki(f"/organizations/{org['id']}/devices?macs[]={ap}")
        if devs:
            net = devs[0]["networkId"]
            break
    if not net:
        sys.exit(f"AP {ap} not found in your organizations")
    rows = meraki(f"/networks/{net}/clients?timespan={a.minutes * 60}&perPage=1000")
    s = salt()
    for r in rows:
        r["mac_hash"] = mac_hash(normalize_mac(r["mac"]), s)
        u = r.get("usage") or {}
        r["usage_MB"] = round(((u.get("sent") or 0) + (u.get("recv") or 0)) / 1024, 1)
        r["name"] = r.get("description") or r.get("dhcpHostname") or ""
        r["via"] = r.get("recentDeviceName") or ""
        r["pred"] = r.get("deviceTypePrediction") or ""
    rows.sort(key=lambda r: r.get("lastSeen") or "", reverse=True)
    print(f"\n== Meraki clients on network {net}, last {a.minutes} min ==")
    table(rows, ["mac", "mac_hash", "name", "manufacturer", "os", "pred", "ip", "ssid",
                 "via", "status", "usage_MB", "firstSeen", "lastSeen"])
    hashes = [r["mac_hash"] for r in rows]
    if hashes:
        behaviour(hashes, a.days)
    print("\nNext: with the owner's consent, watch a device:"
          '\n  python3 tools/watchlist.py add <mac> "<label>" --site "Site B"')


def profile(a):
    hashes = list(a.hash or [])
    if a.macs:
        s = salt()
        for m in a.macs:
            n = normalize_mac(m) or sys.exit(f"invalid MAC {m}")
            hashes.append(mac_hash(n, s))
            print(f"{n} -> {hashes[-1]}")
    if not hashes:
        sys.exit("give MACs or --hash")
    behaviour(hashes, a.days)


p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("cmd", choices=["now", "clients", "profile"])
p.add_argument("macs", nargs="*")
p.add_argument("--hash", action="append")
p.add_argument("--site", default=os.environ.get("OSL_SITE", "Site B"),
               help="site name as configured in SITES (default: $OSL_SITE or Site B)")
p.add_argument("--ap", default="{{MAC_AP_3}}", help="any AP/FW MAC of the site (finds its network)")
p.add_argument("--minutes", type=int, default=15)
p.add_argument("--days", type=int, default=30)
a = p.parse_args()
if a.cmd == "clients" and a.minutes == 15:
    a.minutes = 60
{"now": now, "clients": clients, "profile": profile}[a.cmd](a)
