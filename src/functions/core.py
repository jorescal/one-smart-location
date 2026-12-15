"""Pure logic (no GCP imports) so it can be unit-tested locally.

- parse_payload(): Meraki Scanning API v2 or v3 body -> normalized sightings
- transition():    presence state machine -> new state + events
- sign():          HMAC signature for outbound webhooks
"""
from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import datetime, timedelta, timezone

UTC = timezone.utc


# ---------- MAC helpers ----------

def normalize_mac(mac: str | None) -> str | None:
    if not mac:
        return None
    m = mac.strip().lower().replace("-", ":").replace(".", "")
    if ":" not in m and len(m) == 12:
        m = ":".join(m[i:i + 2] for i in range(0, 12, 2))
    parts = m.split(":")
    if len(parts) != 6 or not all(len(p) == 2 for p in parts):
        return None
    try:
        int(m.replace(":", ""), 16)
    except ValueError:
        return None
    return m


def is_randomized(mac: str) -> bool:
    """Locally-administered bit set -> private/randomized MAC (iOS/Android)."""
    return bool(int(mac[0:2], 16) & 0x02)


def hash_mac(mac: str, salt: str) -> str:
    """Keyed, irreversible id for analytics. Raw MACs never leave the processor
    except for watchlist devices you registered yourself."""
    return hmac.new(salt.encode(), mac.encode(), hashlib.sha256).hexdigest()[:16]


# ---------- time / rssi ----------

def parse_time(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):  # v2 seenEpoch
        return datetime.fromtimestamp(value, tz=UTC)
    s = str(value).strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def num(v) -> float | None:
    """Meraki v2 sends "NaN" strings for unknown lat/lng. -> None."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f  # NaN check


def to_dbm(rssi) -> float | None:
    """v3 reports dBm (negative). Legacy RSSI is positive: dBm = RSSI - 95."""
    r = num(rssi)
    if r is None or r == 0:          # v2 reports 0 for associated clients = unknown
        return None
    return r - 95 if r > 0 else r


# ---------- payload parsing ----------

def parse_payload(body) -> list[dict]:
    """Accepts the full Meraki POST body (v2 or v3), or a bare observations list.
    Returns one dict per client with the latest data point. The shared `secret`
    in the body is deliberately dropped."""
    if isinstance(body, (bytes, str)):
        body = json.loads(body)

    if isinstance(body, list):
        observations, network_id, radio, version = body, None, None, "3"
        data = {}
    else:
        data = body.get("data") or {}
        observations = data.get("observations") or []
        network_id = data.get("networkId")
        radio = body.get("type")
        version = str(body.get("version", "3"))

    out = []
    for ob in observations:
        mac = normalize_mac(ob.get("clientMac"))
        if not mac:
            continue
        if version.startswith("2"):
            loc = ob.get("location") or {}
            s = {
                "time": parse_time(ob.get("seenTime")) or parse_time(ob.get("seenEpoch")),
                "rssi_dbm": to_dbm(ob.get("rssi")),
                "nearest_ap_mac": normalize_mac(data.get("apMac")),
                "lat": num(loc.get("lat")), "lng": num(loc.get("lng")),
                "floor_plan_id": None,
            }
        else:
            locs = ob.get("locations") or []
            latest = ob.get("latestRecord") or {}
            best = max(locs, key=lambda l: parse_time(l.get("time")) or datetime.min.replace(tzinfo=UTC), default={})
            recs = [r for r in (best.get("rssiRecords") or []) if r.get("rssi") is not None]
            rssi_vals = [r["rssi"] for r in recs]
            strongest = max(recs, key=lambda r: r["rssi"], default={})
            times = [t for t in (parse_time(latest.get("time")), parse_time(best.get("time"))) if t]
            s = {
                "time": max(times) if times else None,
                "rssi_dbm": to_dbm(latest.get("nearestApRssi")) if latest.get("nearestApRssi") is not None
                            else (to_dbm(max(rssi_vals)) if rssi_vals else None),
                "nearest_ap_mac": normalize_mac(latest.get("nearestApMac")) or normalize_mac(strongest.get("apMac")),
                "lat": num(best.get("lat")), "lng": num(best.get("lng")),
                "floor_plan_id": best.get("floorPlanId"),
            }
        s.update({
            "network_id": network_id or ob.get("networkId"),
            "mac": mac,
            "randomized": is_randomized(mac),
            "radio": radio,
            "ssid": ob.get("ssid"),
            "manufacturer": ob.get("manufacturer"),
            "os": ob.get("os"),
        })
        out.append(s)
    return out


# ---------- sites ----------

def parse_mac_list(value: str | None) -> set[str]:
    """'aa:bb:..,cc:dd:..' -> normalized set."""
    return {m for m in (normalize_mac(x) for x in (value or "").split(",")) if m}


def parse_sites(value: str | None) -> dict[str, str]:
    """'ONC HQ=00:18:..,0c:8d:..;Quinta JoTe=bc:db:..,0c:8d:..' -> {ap_mac: site name}.
    Empty -> {} (no site filter, network id used as site)."""
    out: dict[str, str] = {}
    for part in (value or "").split(";"):
        if "=" not in part:
            continue
        name, macs = part.split("=", 1)
        for m in parse_mac_list(macs):
            out[m] = name.strip()
    return out


def site_of(sighting: dict, sites: dict[str, str]) -> str | None:
    """Site of the AP that heard the client. No mapping configured -> network id.
    AP not in the mapping -> None (sighting ignored)."""
    if not sites:
        return sighting.get("network_id")
    return sites.get(sighting.get("nearest_ap_mac"))


# ---------- presence state machine ----------

def _event(kind: str, key: dict, **fields) -> dict:
    ev = {"eventId": str(uuid.uuid4()), "type": kind, **key, **fields}
    for k, v in list(ev.items()):
        if isinstance(v, datetime):
            ev[k] = v.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return ev


def transition(prev: dict | None, sighting: dict, now: datetime, absence: timedelta,
               label: str | None = None) -> tuple[dict | None, list[dict]]:
    """prev = stored presence doc or None. Returns (new_doc or None if no change, events)."""
    t = sighting["time"] or now
    if t < now - absence:            # late/stale delivery: don't flip state on old data
        return None, []
    key = {"site": sighting.get("site"), "networkId": sighting["network_id"],
           "mac": sighting["mac"], "label": label}
    events: list[dict] = []

    if prev and prev.get("lastSeen") and t <= prev["lastSeen"]:
        return None, []              # out-of-order / duplicate

    if prev and prev.get("state") == "present" and t - prev["lastSeen"] <= absence:
        doc = {**prev, "lastSeen": t, "lastRssi": sighting["rssi_dbm"],
               "nearestApMac": sighting["nearest_ap_mac"]}
        return doc, []

    if prev and prev.get("state") == "present":
        # sweeper missed the departure; emit it before the new arrival
        events.append(_event("mac.no_longer_detected", key, time=prev["lastSeen"] + absence,
                             firstSeen=prev["firstSeen"], lastSeen=prev["lastSeen"],
                             durationMinutes=round((prev["lastSeen"] - prev["firstSeen"]).total_seconds() / 60, 1)))

    doc = {"site": sighting.get("site"), "networkId": sighting["network_id"], "mac": sighting["mac"], "label": label,
           "state": "present", "firstSeen": t, "lastSeen": t,
           "lastRssi": sighting["rssi_dbm"], "nearestApMac": sighting["nearest_ap_mac"]}
    events.append(_event("mac.detected", key, time=t, rssi=sighting["rssi_dbm"],
                         nearestApMac=sighting["nearest_ap_mac"]))
    return doc, events


def departure(prev: dict, now: datetime, absence: timedelta) -> tuple[dict | None, dict | None]:
    """Used by the sweeper. Returns (updated doc, event) or (None, None) if still present."""
    if prev.get("state") != "present" or now - prev["lastSeen"] <= absence:
        return None, None
    doc = {**prev, "state": "absent", "leftAt": prev["lastSeen"]}
    ev = _event("mac.no_longer_detected",
                {"site": prev.get("site"), "networkId": prev["networkId"], "mac": prev["mac"], "label": prev.get("label")},
                time=now, firstSeen=prev["firstSeen"], lastSeen=prev["lastSeen"],
                durationMinutes=round((prev["lastSeen"] - prev["firstSeen"]).total_seconds() / 60, 1))
    return doc, ev


# ---------- pipeline heartbeat ----------

def heartbeat(newest: dict, sites: list, now: datetime, max_age: timedelta) -> dict:
    """newest = {site: datetime of its latest sighting}. Ages only: no MACs, counts or ids.
    ok is False if any site is older than max_age or has no recent sighting (age None)."""
    ages = {s: (round(max(0.0, (now - newest[s]).total_seconds()) / 60, 1) if newest.get(s) else None)
            for s in sites}
    limit = max_age.total_seconds() / 60
    return {"ok": bool(ages) and all(a is not None and a <= limit for a in ages.values()),
            "ageMinutes": ages}



# ---------- anomaly endpoint (item 13b) ----------

def anomaly_hour(now: datetime, settle_minutes: int = 5) -> datetime:
    """Start of the latest complete clock hour, once its late posts have had settle_minutes to
    arrive (Meraki posts are 1-2 min behind). 18:03 -> 16:00, 18:06 -> 17:00 (UTC)."""
    t = (now - timedelta(minutes=settle_minutes)).replace(minute=0, second=0, microsecond=0)
    return t - timedelta(hours=1)


def anomaly_reply(rows: list, sites: list, hour: datetime) -> dict:
    """rows = v_unknown_anomaly rows (dicts) for one hour. Counts and scores only, no MACs.
    A configured site with no row, or with data_ok False, has dataOk False and makes ok False."""
    by_site = {r["site"]: r for r in rows}
    out = {}
    for site in sorted(set(sites) | set(by_site)):
        r = by_site.get(site) or {}
        score = r.get("score")
        out[site] = {
            "unknownNow": r.get("unknown_now"),
            "unknownUsual": r.get("unknown_usual"),
            "usualLow": r.get("usual_low"),
            "usualHigh": r.get("usual_high"),
            "score": None if score is None else round(float(score), 2),
            "anomaly": r.get("anomaly"),
            "flag": {"high": 1, "low": -1}.get(r.get("anomaly"), 0),   # numeric, for PRTG REST Custom v2
            "baselineWeeks": r.get("baseline_weeks"),
            "dataOk": bool(r.get("data_ok")),
        }
    return {"ok": bool(out) and all(v["dataOk"] for v in out.values()),
            "hourStart": hour.isoformat(), "sites": out}


def prtg_anomaly(reply: dict, site: str | None) -> dict:
    """One site of anomaly_reply in PRTG "HTTP Data Advanced" format. The Anomaly channel goes to
    Warning on 1 (more unknown devices than usual) or -1 (fewer); a site that sent no data is an error."""
    entry = (reply.get("sites") or {}).get(site or "")
    if entry is None:
        return {"prtg": {"error": 1, "text": f"unknown site {site!r}; use one of: {', '.join(reply.get('sites') or {})}"}}
    if not entry["dataOk"]:
        return {"prtg": {"error": 1, "text": f"{site}: no sightings in the hour starting {reply.get('hourStart')}"}}
    flag = entry["flag"]
    score = entry["score"]
    text = (f"{site} {reply.get('hourStart')}: {entry['unknownNow']} unknown, usual {entry['unknownUsual']}"
            + (f" (range {entry['usualLow']}-{entry['usualHigh']})" if entry["usualLow"] is not None else "")
            + ("" if score is not None else ", no score yet (under 3 baseline weeks)"))
    return {"prtg": {"text": text, "result": [
        {"channel": "Unknown devices", "value": entry["unknownNow"] or 0, "unit": "Count"},
        {"channel": "Usual for this hour", "value": entry["unknownUsual"] or 0, "unit": "Count"},
        {"channel": "Anomaly score", "value": score or 0, "float": 1, "decimalmode": 2},
        {"channel": "Anomaly", "value": flag, "limitmode": 1, "limitmaxwarning": 0.5, "limitminwarning": -0.5,
         "limitwarningmsg": "unknown-device count far from usual for this hour"},
    ]}}

# ---------- webhook signing ----------

def sign(secret: str, body: bytes, timestamp: str) -> str:
    mac = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return f"sha256={mac}"


def verify(secret: str, body: bytes, timestamp: str, signature: str, now_s: float, tolerance: int = 300) -> bool:
    try:
        if abs(now_s - int(timestamp)) > tolerance:
            return False
    except (TypeError, ValueError):
        return False
    return hmac.compare_digest(sign(secret, body, timestamp), signature or "")
