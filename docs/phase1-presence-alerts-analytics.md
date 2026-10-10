# One Smart Location — presence alerts + location analytics on GCP

Phase 1 of the "One Smart Location and scanning" project:

1. **Alerts:** a webhook event when a watchlisted MAC is **detected** or **no longer detected** (10 min without a sighting), plus an **hourly count** of unknown devices. Unknown devices never get per-device alerts.
2. **Statistics:** Meraki-style capture rate, visitors, passersby, dwell time and loyalty in BigQuery, graphed in Looker Studio.

Everything is additive. It attaches a **new subscription** to the Pub/Sub topic you already have, so the current Firestore writer keeps running untouched.

## Confirmed environment (2026-10-01, see FINDINGS-2026-10-01.md)

- Project `{{GCP_PROJECT_ID}}`, region `us-central1`, topic `scanning-api-post`
- Meraki → `meraki_to_pubsub` → Pub/Sub → `pubsub_to_firestore` → Firestore `MerakiObservation`
- Scanning API **v2** (`DevicesSeen`), one message per AP, `lat/lng` may be `"NaN"`, `rssi` 0 for associated clients
- **Update 2026-10-09:** Quinta JoTe wireless now posts **v3** (randomized MACs included; v2 excludes them). ONC HQ still v2. Both formats are parsed by `core.parse_payload()`; see PROJECT-STATUS.md §5b
- The current writer stores the Meraki `secret` in Firestore (fix + `tools/firestore_strip_secret.py`)

Deploy command for this environment:

```bash
PROJECT={{GCP_PROJECT_ID}} RAW_TOPIC=scanning-api-post REGION=us-central1 \
  SITES='ONC HQ={{MAC_AP_RANCHO}},{{MAC_AP_APARTA}},{{MAC_FW_ONCHQ}};Quinta JoTe={{MAC_FW_QUINTAJOTE}},{{MAC_AP_POOL_JOTE}}' \
  bash deploy/deploy.sh
```

Sites counted in phase 1 (two sites, five devices):

| Site | AP / device MACs |
|---|---|
| ONC HQ | `{{MAC_AP_RANCHO}}` (Rancho AP), `{{MAC_AP_APARTA}}` (Aparta AP), `{{MAC_FW_ONCHQ}}` (ONCHQ FW) |
| Quinta JoTe | `{{MAC_FW_QUINTAJOTE}}` (Quinta JoTe FW), `{{MAC_AP_POOL_JOTE}}` (AP Pool JoTe) |

Alerts go to the built-in **osl-alert-sink** (signature-checked, stored in Firestore `alerts/`, logged as `[ALERT] …`).
To switch to n8n later: re-run deploy with `WEBHOOK_URL=https://…` (no code change).

## Data retention and storage (stay under the free tiers)

| Data | Where | Kept | Purged by |
|---|---|---|---|
| Sightings (hashed MAC, signal, time, site, AP) | BigQuery `location.sightings` | **400 days** | Partition expiry (daily) |
| Visitor days (one row per visitor per site per day) | BigQuery `location.visitor_days` | **430 days** (400 + 30-day loyalty look-back) | Partition expiry (daily) |
| Graph figures (`v_daily`, `v_hourly`, `v_loyalty`, `v_sessions`) | BigQuery views | not stored | — |
| MAC alert history (`DETECTED`, `LEFT`, hourly summaries) | Firestore `alerts/` | **400 days** (`ALERT_RETENTION_DAYS`) | Firestore TTL on `expireAt` |
| Current presence per watched device | Firestore `presence/` | 1 doc per device and site | overwritten |
| Watchlist | Firestore `watchlist/` | until you disable or delete it | manual |
| `[ALERT]` log lines | Cloud Logging | 30 days | log bucket retention |

Loyalty reads `visitor_days`, which is kept 30 days longer than the sightings, so every day in the 400-day window
has its full 30-day look-back. `history_complete` is FALSE only for the first 29 days after collection started
(2026-10-07); use it as a filter or a note in Looker Studio.

Free tiers: BigQuery storage 10 GiB/month and 1 TiB queries/month; Firestore 1 GiB storage. At the measured rate
(~18k sightings/day) 400 days of sightings is about 1–2 GB, `visitor_days` a few MB and alerts well under 100 MB.

Check storage (Cloud Shell):

```bash
for t in sightings visitor_days; do
  bq show --format=json {{GCP_PROJECT_ID}}:location.$t \
   | python3 -c "import json,sys; d=json.load(sys.stdin); print('$t', round(int(d['numBytes'])/1024**3,4), 'GiB', d['numRows'], 'rows')"
done
```

If the sightings table ever approaches ~8 GiB, lower its retention, e.g. 180 days:
`bq update --time_partitioning_expiration 15552000 {{GCP_PROJECT_ID}}:location.sightings`
(visitor_days and loyalty are unaffected).

## Architecture

```
Meraki Scanning API ──POST──► existing receiver ──► Pub/Sub RAW_TOPIC ──► (existing) Firestore writer
                                                        │
                                                        └─► osl-process-observations  (new subscription)
                                                              ├─ watchlist MAC? → Firestore presence/{net}_{mac}
                                                              │                  state change → Pub/Sub presence-events
                                                              └─ every sighting (hashed MAC) → BigQuery location.sightings
Cloud Scheduler (1 min)  ─► osl-sweep-absences   → present & lastSeen > 10 min → "no_longer_detected"
Cloud Scheduler (hourly) ─► osl-unknown-summary  → BigQuery counts → "unknown.summary"
Pub/Sub presence-events  ─► osl-deliver-webhook  → signed POST to WEBHOOK_URL (n8n)
                         └► (phase 2) a second subscriber, e.g. Telegram/email, with no changes to the rest
BigQuery views v_sessions / v_daily / v_hourly / v_loyalty ─► Looker Studio
```

| Piece | Where |
|---|---|
| Pure logic (parsing v2/v3, state machine, signing) | `functions/core.py`, tested in `tests/test_core.py` |
| Cloud Functions (4 entry points, one codebase) | `functions/main.py` |
| BigQuery table + analytics views | `bigquery/` |
| One-shot deploy | `deploy/deploy.sh` |
| Watchlist management | `tools/watchlist.py` |
| Read-only discovery of the existing GCP pipeline | `tools/gcp_discovery.sh` |
| Meraki config + AP list audit | `tools/meraki_location_audit.py` |

## Before deploying: discover the existing pipeline (read-only)

1. Open **Google Cloud Shell** (console.cloud.google.com → `>_` icon, top right). It's already logged in and has `gcloud`, `python3` and `curl`. On a Mac, install the Google Cloud CLI and run `gcloud auth login` first.
2. Upload `tools/gcp_discovery.sh` (Cloud Shell ⋮ menu → Upload), then:
   ```bash
   gcloud projects list                                  # find your project id
   PROJECT=<project-id> bash gcp_discovery.sh             # add TOPIC=<name> if you have several topics
   ```
3. Download `gcp_discovery_report.txt` (⋮ → Download) into the "Location and scanning" folder. MACs, IPs, coordinates and the secret are replaced with fake values. Your own AP MACs are kept.
4. For the AP names and MACs (to map APs to sites), run `MERAKI_API_KEY=… python3 tools/meraki_location_audit.py`.

Roles needed: Viewer, plus Pub/Sub Editor (to create and delete one temporary subscription) and Storage Object Viewer (to read the function source). Owner covers all of these.

## Deploy

```bash
PROJECT=my-gcp-project RAW_TOPIC=my-meraki-topic REGION=us-central1 \
  SITES='<Site>=<ap mac>,<ap mac>;<Site>=<ap mac>' bash deploy/deploy.sh
python3 tools/watchlist.py add 00:00:5e:00:53:01 "Jorge phone"
python3 tools/watchlist.py status
```

Local tests (no GCP needed): `python3 -m unittest discover -s tests`

**Assumption to confirm:** each message on `RAW_TOPIC` contains the Meraki POST body, either `{version, type, data:{networkId, observations}}` (v3 or v2) or a bare observations list. If your receiver reshapes it, only `core.parse_payload()` changes.

## Webhook contract

`POST WEBHOOK_URL`. Body is the event JSON. Headers:

| Header | Value |
|---|---|
| `X-OSL-Event-Id` | unique id. Deliveries are at-least-once, so dedupe on this. |
| `X-OSL-Event-Type` | `mac.detected` · `mac.no_longer_detected` · `unknown.summary` |
| `X-OSL-Timestamp` | unix seconds |
| `X-OSL-Signature` | `sha256=` + HMAC-SHA256(secret, `timestamp + "." + rawBody`) |

A non-2xx response makes Pub/Sub retry with backoff.

```json
{"eventId":"…","type":"mac.detected","networkId":"N_…","mac":"00:00:5e:00:53:01","label":"Jorge phone",
 "time":"2026-09-26T15:00:00Z","rssi":-62,"nearestApMac":"00:00:5e:00:53:aa"}

{"eventId":"…","type":"mac.no_longer_detected","networkId":"N_…","mac":"00:00:5e:00:53:01","label":"Jorge phone",
 "time":"2026-09-26T15:41:00Z","firstSeen":"2026-09-26T15:00:00Z","lastSeen":"2026-09-26T15:30:00Z","durationMinutes":30.0}

{"eventId":"summary-N_…-2026092616","type":"unknown.summary","networkId":"N_…",
 "windowStart":"…","windowEnd":"…","unknownDevices":42,"newDevices":17}
```

**n8n signature check** (Code node right after the Webhook node, with "Raw Body" enabled):

```js
const crypto = require('crypto');
const h = $input.first().json.headers;
const raw = Buffer.from($input.first().binary.data.data, 'base64').toString();
const expected = 'sha256=' + crypto.createHmac('sha256', $env.OSL_WEBHOOK_SECRET)
  .update(h['x-osl-timestamp'] + '.' + raw).digest('hex');
if (expected !== h['x-osl-signature'] || Math.abs(Date.now()/1000 - h['x-osl-timestamp']) > 300)
  throw new Error('bad signature');
return [{ json: JSON.parse(raw) }];
```

## Looker Studio

Add data source → BigQuery → `PROJECT.location`:

- `v_daily`: time series of visitors vs passersby, capture rate, engagement buckets (the Meraki "Proximity" and "Engagement" graphs)
- `v_hourly`: visitors by hour for a single day
- `v_loyalty`: stacked bars of first_time / daily / weekly / monthly_plus

## How the metrics are computed (see `bigquery/views.sql`)

- Session: sightings at ≥ −85 dBm, with a gap of 20 min or more starting a new session.
- Visit: the session reached ≥ −80 dBm and lasted ≥ 5 min. These are Meraki's RSSI 15/10 thresholds converted with dBm = RSSI − 95.
- Passerby: seen that day but never a visitor. Randomized MACs are excluded from both, as Meraki does.
- Loyalty is an approximation of Meraki's buckets over a trailing 30-day window.
- Days and hours are in America/Costa_Rica time.

## Privacy and limits

- BigQuery only stores `mac_hash` (a keyed HMAC with `osl-mac-salt` from Secret Manager). Raw MACs exist only in `presence/` for the devices you registered.
- The Meraki `secret` is dropped at parse time. Check that your existing Firestore writer isn't storing it.
- Watchlist matching needs a stable MAC. Phones associated to your SSID with private addressing turned off work. Unassociated phones probe with random MACs and won't match.
- **Sites:** `SITES` maps AP MACs to site names. Only listed APs are counted, alerts say which site, and statistics are grouped by site. Presence is per site, so a phone moving from ONC HQ to Quinta JoTe produces "left ONC HQ" + "detected at Quinta JoTe". Moving between the Rancho and Aparta APs stays inside ONC HQ (no alert); the AP that heard each sighting is still kept in BigQuery (`nearest_ap_mac`) for per-AP analysis later.
- With 2 APs, v3 gives presence and RSSI but no coordinates (it needs 3). Presence alerts and all the statistics above still work.
- Rough cost at 2–3 APs: within or near the free tiers (about 1.4k scheduler invocations a day, small BigQuery storage). The per-minute sweeper is the main fixed cost, a few cents a month.
