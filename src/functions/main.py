"""Cloud Functions (gen2) entry points. One source folder, four functions:

  process_observations  Pub/Sub (raw Meraki topic, new subscription) -> presence state,
                        watchlist events, BigQuery rows
  sweep_absences        HTTP, Cloud Scheduler every minute -> "no longer detected" events
  unknown_summary       HTTP, Cloud Scheduler hourly -> one summary event (counts only)
  deliver_webhook       Pub/Sub (presence-events) -> signed POST to WEBHOOK_URL
  daily_rollup          HTTP, Cloud Scheduler hourly -> MERGE last 3 days of visits into
                        visitor_days (feeds the loyalty view, kept 430 days)
  heartbeat             HTTP, public GET: minutes since the newest sighting per site, for
                        monitoring (PRTG polls it). Ages only, cached 60 s.
  anomaly               HTTP GET with key (header X-OSL-Key): per-site unknown-device count, usual
                        count and anomaly score for the latest complete hour (item 13b), plain JSON
                        or PRTG format (?format=prtg&site=...). Recomputed once an hour.
  alert_sink            HTTP: simple built-in webhook target. Verifies the signature,
                        stores alerts/{eventId} in Firestore and writes a log line.

Config (env vars; secrets injected from Secret Manager):
  GCP_PROJECT, EVENTS_TOPIC=presence-events, BQ_TABLE=project.location.sightings,
  ABSENCE_MINUTES=10, SITES='ONC HQ=mac,mac;Quinta JoTe=mac,mac', MAC_SALT (secret), WEBHOOK_URL (secret), WEBHOOK_SECRET (secret), ANOMALY_KEY (secret)
"""
import base64
import hmac
import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone

import functions_framework
import requests
from google.cloud import bigquery, firestore, pubsub_v1

import core

PROJECT = os.environ.get("GCP_PROJECT")
EVENTS_TOPIC = os.environ.get("EVENTS_TOPIC", "presence-events")
BQ_TABLE = os.environ.get("BQ_TABLE")
ABSENCE = timedelta(minutes=int(os.environ.get("ABSENCE_MINUTES", "10")))
ALERT_RETENTION = timedelta(days=int(os.environ.get("ALERT_RETENTION_DAYS", "400")))  # Firestore TTL on alerts/
MAC_SALT = os.environ.get("MAC_SALT", "")
# AP MAC -> site name. Only APs listed here are counted (alerts + statistics).
# Empty = every AP, with the Meraki network id used as the site.
SITES = core.parse_sites(os.environ.get("SITES"))

WATCHLIST = "watchlist"      # watchlist/{mac}: {label, enabled, sites?: [..]}  (empty sites = all)
PRESENCE = "presence"        # presence/{site}_{mac}

_db = _pub = _bq = None
_watch_cache = {"at": 0.0, "items": {}}


def db():
    global _db
    _db = _db or firestore.Client(project=PROJECT)
    return _db


def pub():
    global _pub
    _pub = _pub or pubsub_v1.PublisherClient()
    return _pub


def bq():
    global _bq
    _bq = _bq or bigquery.Client(project=PROJECT)
    return _bq


def now():
    return datetime.now(timezone.utc)


def watchlist() -> dict:
    """Cached 60 s so we don't read Firestore on every message."""
    if time.time() - _watch_cache["at"] > 60:
        items = {}
        for d in db().collection(WATCHLIST).where("enabled", "==", True).stream():
            mac = core.normalize_mac(d.id)
            if mac:
                items[mac] = d.to_dict()
        _watch_cache.update(at=time.time(), items=items)
    return _watch_cache["items"]


def publish(events):
    topic = pub().topic_path(PROJECT, EVENTS_TOPIC)
    futures = [pub().publish(topic, json.dumps(e).encode(), type=e["type"]) for e in events]
    for f in futures:
        f.result(timeout=30)
    for e in events:
        logging.info("event %s %s %s", e["type"], e.get("label") or "", e.get("site"))


# ---------------- 1. process_observations ----------------

@firestore.transactional
def _apply(tx, ref, sighting, label):
    snap = ref.get(transaction=tx)
    prev = snap.to_dict() if snap.exists else None
    doc, events = core.transition(prev, sighting, now(), ABSENCE, label)
    if doc:
        tx.set(ref, doc)
    return events


@functions_framework.cloud_event
def process_observations(cloud_event):
    raw = base64.b64decode(cloud_event.data["message"]["data"])
    sightings = []
    for s in core.parse_payload(raw):
        s["site"] = core.site_of(s, SITES)
        if s["site"]:
            sightings.append(s)
    if not sightings:
        return

    wl = watchlist()
    events, rows = [], []
    for s in sightings:
        entry = wl.get(s["mac"])
        if entry and (not entry.get("sites") or s["site"] in entry["sites"]):
            ref = db().collection(PRESENCE).document(f"{s['site']}_{s['mac']}".replace("/", "-"))
            events += _apply(db().transaction(), ref, s, entry.get("label"))

        rows.append({   # analytics row: hashed id only
            "time": (s["time"] or now()).isoformat(),
            "site": s["site"],
            "network_id": s["network_id"],
            "mac_hash": core.hash_mac(s["mac"], MAC_SALT),
            "randomized": s["randomized"],
            "watchlist": bool(entry),
            "radio": s["radio"],
            "rssi_dbm": s["rssi_dbm"],
            "nearest_ap_mac": s["nearest_ap_mac"],
            "lat": s["lat"], "lng": s["lng"],
            "floor_plan_id": s["floor_plan_id"],
            "ssid": s["ssid"], "manufacturer": s["manufacturer"], "os": s["os"],
        })

    if events:
        publish(events)
    if BQ_TABLE and rows:
        errors = bq().insert_rows_json(BQ_TABLE, rows)
        if errors:
            raise RuntimeError(f"BigQuery insert errors: {errors[:3]}")  # Pub/Sub retries


# ---------------- 2. sweep_absences ----------------

@firestore.transactional
def _depart(tx, ref):
    snap = ref.get(transaction=tx)
    if not snap.exists:
        return None
    doc, ev = core.departure(snap.to_dict(), now(), ABSENCE)
    if doc:
        tx.set(ref, doc)
    return ev


@functions_framework.http
def sweep_absences(request):
    cutoff = now() - ABSENCE
    q = (db().collection(PRESENCE)
         .where("state", "==", "present")
         .where("lastSeen", "<", cutoff))
    events = [ev for d in q.stream() if (ev := _depart(db().transaction(), d.reference))]
    if events:
        publish(events)
    return {"departures": len(events)}


# ---------------- 3. unknown_summary ----------------

SUMMARY_SQL = """
WITH last_hour AS (
  SELECT site, mac_hash
  FROM `{table}`
  WHERE time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 1 HOUR)
    AND NOT watchlist AND NOT randomized
  GROUP BY 1, 2
),
seen_before AS (
  SELECT DISTINCT site, mac_hash
  FROM `{table}`
  WHERE time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 30 DAY)
    AND time <  TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 1 HOUR)
)
SELECT l.site,
       COUNT(*) AS unknown_devices,
       COUNTIF(s.mac_hash IS NULL) AS new_devices
FROM last_hour l LEFT JOIN seen_before s USING (site, mac_hash)
GROUP BY 1
"""


@functions_framework.http
def unknown_summary(request):
    rows = list(bq().query(SUMMARY_SQL.format(table=BQ_TABLE)).result())
    t = now()
    events = [{
        "eventId": f"summary-{r.site}-{t:%Y%m%d%H}",
        "type": "unknown.summary",
        "site": r.site,
        "windowStart": (t - timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
        "windowEnd": t.isoformat().replace("+00:00", "Z"),
        "unknownDevices": r.unknown_devices,
        "newDevices": r.new_devices,
    } for r in rows]
    if events:
        publish(events)
    return {"sites": len(events)}


# ---------------- 3b. daily_rollup (visitor days for loyalty) ----------------
# Same visit rules as v_sessions, but only over the last 3 days of sightings so the
# scan stays a few MB (partition pruning on `time`). Idempotent: re-running updates rows.

ROLLUP_SQL = """
MERGE `{dataset}.visitor_days` t
USING (
  WITH s AS (
    SELECT site, mac_hash, time, rssi_dbm
    FROM `{table}`
    WHERE time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 3 DAY)
      AND site IS NOT NULL AND NOT randomized
      AND (rssi_dbm IS NULL OR rssi_dbm >= -85)
  ),
  marked AS (
    SELECT *, IF(TIMESTAMP_DIFF(time, LAG(time) OVER w, MINUTE) <= 20, 0, 1) AS new_session
    FROM s WINDOW w AS (PARTITION BY site, mac_hash ORDER BY time)
  ),
  numbered AS (
    SELECT *, SUM(new_session) OVER (PARTITION BY site, mac_hash ORDER BY time) AS session_no
    FROM marked
  ),
  sessions AS (
    SELECT site, mac_hash, DATE(MIN(time), 'America/Costa_Rica') AS local_date,
           TIMESTAMP_DIFF(MAX(time), MIN(time), SECOND) / 60 AS dwell_minutes,
           (MAX(COALESCE(rssi_dbm, 0)) >= -80 AND TIMESTAMP_DIFF(MAX(time), MIN(time), SECOND) >= 300) AS is_visit
    FROM numbered GROUP BY site, mac_hash, session_no
  )
  SELECT site, mac_hash, local_date, COUNT(*) AS visits, SUM(dwell_minutes) AS dwell_minutes
  FROM sessions
  WHERE is_visit AND local_date >= DATE_SUB(CURRENT_DATE('America/Costa_Rica'), INTERVAL 2 DAY)
  GROUP BY 1, 2, 3
) u
ON t.site = u.site AND t.mac_hash = u.mac_hash AND t.local_date = u.local_date
WHEN MATCHED THEN UPDATE SET visits = u.visits, dwell_minutes = u.dwell_minutes
WHEN NOT MATCHED THEN INSERT (site, mac_hash, local_date, visits, dwell_minutes)
  VALUES (u.site, u.mac_hash, u.local_date, u.visits, u.dwell_minutes)
"""


@functions_framework.http
def daily_rollup(request):
    dataset = BQ_TABLE.rsplit(".", 1)[0]
    job = bq().query(ROLLUP_SQL.format(dataset=dataset, table=BQ_TABLE))
    job.result()
    return {"rows_changed": job.num_dml_affected_rows or 0}


# ---------------- 3c. heartbeat (monitoring) ----------------
# Public on purpose, so it returns ages only. The 60 s cache plus --max-instances=1 caps
# BigQuery at about one small query a minute, however often the URL is called.

HEARTBEAT_MAX_AGE = timedelta(minutes=int(os.environ.get("HEARTBEAT_MAX_AGE_MINUTES", "30")))
HEARTBEAT_SQL = """
SELECT site, MAX(time) AS newest FROM `{table}`
WHERE time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 1 DAY)
GROUP BY site
"""
_beat = {"at": 0.0, "reply": None}


@functions_framework.http
def heartbeat(request):
    if request.method != "GET":
        return {"error": "Invalid method"}, 405
    if time.time() - _beat["at"] > 60:
        try:
            rows = bq().query(HEARTBEAT_SQL.format(table=BQ_TABLE)).result(timeout=20)
            newest = {r.site: r.newest for r in rows}
            reply = core.heartbeat(newest, sorted(set(SITES.values())), now(), HEARTBEAT_MAX_AGE), 200
        except Exception as e:
            logging.error("heartbeat query failed: %s", e)
            reply = {"ok": False, "error": "query failed"}, 503
        _beat.update(at=time.time(), reply=reply)
    return _beat["reply"]



# ---------------- 3d. anomaly (monitoring, item 13b) ----------------
# Counts can show when a site is busy or empty, so unlike heartbeat this one needs a key
# (secret osl-anomaly-key; header X-OSL-Key, or ?key= for clients that cannot send headers).
# v_unknown_anomaly scans about 110 MB, so the reply is computed once per completed hour and
# cached (with --max-instances=1): about 24 queries a day however often PRTG polls.

ANOMALY_KEY = os.environ.get("ANOMALY_KEY", "")
ANOMALY_SQL = """
SELECT site, unknown_now, unknown_usual, usual_low, usual_high, baseline_weeks, score, anomaly, data_ok
FROM `{dataset}.v_unknown_anomaly`
WHERE hour_start = @hour
"""
_anom = {"hour": None, "at": 0.0, "reply": None, "status": 503}


def _anomaly_reply():
    hour = core.anomaly_hour(now())
    stale = _anom["hour"] != hour or (_anom["status"] != 200 and time.time() - _anom["at"] > 60)
    if stale:
        try:
            cfg = bigquery.QueryJobConfig(query_parameters=[bigquery.ScalarQueryParameter("hour", "TIMESTAMP", hour)])
            dataset = BQ_TABLE.rsplit(".", 1)[0]
            rows = [dict(r.items()) for r in bq().query(ANOMALY_SQL.format(dataset=dataset), job_config=cfg).result(timeout=60)]
            reply, status = core.anomaly_reply(rows, sorted(set(SITES.values())), hour), 200
        except Exception as e:
            logging.error("anomaly query failed: %s", e)
            reply, status = {"ok": False, "error": "query failed"}, 503
        _anom.update(hour=hour, at=time.time(), reply=reply, status=status)
    return _anom["reply"], _anom["status"]


@functions_framework.http
def anomaly(request):
    if request.method != "GET":
        return {"error": "Invalid method"}, 405
    if not ANOMALY_KEY:
        logging.error("ANOMALY_KEY not configured")
        return {"error": "not configured"}, 500
    key = request.headers.get("X-OSL-Key") or request.args.get("key") or ""
    if not hmac.compare_digest(key.encode(), ANOMALY_KEY.encode()):
        return {"error": "forbidden"}, 403
    reply, status = _anomaly_reply()
    if request.args.get("format") == "prtg":
        if status != 200:
            return {"prtg": {"error": 1, "text": "anomaly query failed"}}, 200
        return core.prtg_anomaly(reply, request.args.get("site")), 200
    return reply, status

# ---------------- 4. deliver_webhook ----------------

@functions_framework.cloud_event
def deliver_webhook(cloud_event):
    body = base64.b64decode(cloud_event.data["message"]["data"])
    event = json.loads(body)
    ts = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "X-OSL-Event-Id": event["eventId"],        # receivers dedupe on this
        "X-OSL-Event-Type": event["type"],
        "X-OSL-Timestamp": ts,
        "X-OSL-Signature": core.sign(os.environ["WEBHOOK_SECRET"], body, ts),
    }
    r = requests.post(os.environ["WEBHOOK_URL"], data=body, headers=headers, timeout=10)
    if r.status_code >= 300:
        # raising makes Pub/Sub retry with backoff (deploy with --retry)
        raise RuntimeError(f"webhook {r.status_code}: {r.text[:200]}")



# ---------------- 5. alert_sink (simple built-in webhook target) ----------------

@functions_framework.http
def alert_sink(request):
    body = request.get_data()
    h = request.headers
    if not core.verify(os.environ["WEBHOOK_SECRET"], body, h.get("X-OSL-Timestamp"),
                       h.get("X-OSL-Signature"), time.time()):
        return {"error": "bad signature"}, 401
    event = json.loads(body)
    db().collection("alerts").document(event["eventId"]).set(        # idempotent on retries
        {**event, "receivedAt": firestore.SERVER_TIMESTAMP,
         "expireAt": now() + ALERT_RETENTION})                     # Firestore TTL deletes it then
    who = event.get("label") or event.get("mac") or ""
    msg = {
        "mac.detected": f"DETECTED {who} at {event.get('site')}",
        "mac.no_longer_detected": f"LEFT {who} from {event.get('site')} after {event.get('durationMinutes')} min",
        "unknown.summary": f"{event.get('site')}: {event.get('unknownDevices')} unknown devices last hour "
                           f"({event.get('newDevices')} new)",
    }.get(event.get("type"), event.get("type"))
    print(json.dumps({"severity": "NOTICE", "message": f"[ALERT] {msg}", "event": event}))
    return "", 204
