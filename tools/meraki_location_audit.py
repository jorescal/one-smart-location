#!/usr/bin/env python3
"""Read-only audit of Meraki Location & Scanning config.

Answers: which networks have analytics / Scanning API on, where Meraki POSTs
(Cloud Function vs n8n), receiver health, API version, and AP/floor-plan counts
(v3 needs >= 3 APs for coordinates). Secrets and validators are masked.

Usage:
    export MERAKI_API_KEY=...        # never hardcode
    python3 meraki_location_audit.py [--org ORG_ID]
Makes GET requests only.
"""
import argparse
import json
import os
import sys
import time
import urllib.request
import urllib.error

BASE = "https://api.meraki.com/api/v1"


def get(path):
    key = os.environ.get("MERAKI_API_KEY")
    if not key:
        sys.exit("Set MERAKI_API_KEY in your environment.")
    req = urllib.request.Request(
        BASE + path,
        headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
    )
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read() or "null")
        except urllib.error.HTTPError as e:
            if e.code == 429:  # rate limited: honor Retry-After
                time.sleep(int(e.headers.get("Retry-After", "2")))
                continue
            if e.code in (400, 404):
                return None
            raise
    raise RuntimeError(f"Rate limited too long on {path}")


def mask(s):
    if not s:
        return s
    return s[:2] + "…" + s[-2:] if len(s) > 6 else "…"


def classify(url):
    u = (url or "").lower()
    if "cloudfunctions.net" in u or ".run.app" in u:
        return "GCP Cloud Function / Cloud Run"
    if "n8n" in u:
        return "n8n"
    return "other / unknown"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--org")
    args = ap.parse_args()

    orgs = get("/organizations") or []
    if args.org:
        orgs = [o for o in orgs if o["id"] == args.org]

    for org in orgs:
        print(f"\n=== Org {org['name']} ({org['id']}) ===")
        scan = get(f"/organizations/{org['id']}/wireless/location/scanning/byNetwork?perPage=250") or {}
        for item in scan.get("items", []):
            nid = item["networkId"]
            api = item.get("api", {})
            print(f"\n-- {item.get('name')} ({nid})")
            print(f"   analytics enabled : {item.get('enabled')}")
            print(f"   scanning API      : {api.get('enabled')}  validator={mask((api.get('validator') or {}).get('string'))}")

            devices = get(f"/networks/{nid}/devices") or []
            aps = [d for d in devices if str(d.get("model", "")).startswith(("MR", "CW"))]
            note = "" if len(aps) >= 3 else "  <-- v3 needs >= 3 APs for lat/lng/x/y"
            print(f"   access points     : {len(aps)}{note}")

            for d in aps:  # use these MACs for SITE_AP_MACS (e.g. only the Rancho AP)
                print(f"     AP  {d.get('name') or '(no name)':20} mac={d.get('mac')}  model={d.get('model')}  tags={d.get('tags') or []}")

            fps = get(f"/networks/{nid}/floorPlans") or []
            print(f"   floor plans       : {len(fps)}")

            servers = get(f"/networks/{nid}/locationScanning/httpServers") or {}
            for ep in servers.get("endpoints", []):
                hs = ep.get("httpServer", {})
                print(f"   receiver          : v{ep.get('scanningApiVersion')} {ep.get('radioType')} -> {hs.get('url')}")
                print(f"     mechanism       : {classify(hs.get('url'))}")
                print(f"     sharedSecret    : {mask(hs.get('sharedSecret'))}  validatedAt={hs.get('validatedAt')}")
                print(f"     successAt       : {ep.get('successAt')}  errorAt={ep.get('errorAt')}")
                if ep.get("postErrors"):
                    print(f"     postErrors      : {ep.get('postErrors')}")

    print("\nTo rotate the shared secret (NOT sent by this script):")
    print('  PUT /networks/{networkId}/locationScanning/httpServers')
    print('  {"endpoints":[{"scanningApiVersion":3,"radioType":"WiFi",'
          '"httpServer":{"url":"<same url>","sharedSecret":"<new secret>"}}]}')
    print("  Update the receiver's secret (Secret Manager/env) in the same change.")


if __name__ == "__main__":
    main()
