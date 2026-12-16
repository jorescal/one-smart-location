# One Smart Location and Scanning

**Live demo dashboard (public, no login): https://lookerstudio.google.com/reporting/a05d8e33-2949-4988-b0bb-5bcbbcd004bf**: visitors, passersby, capture rate, dwell time,
loyalty and visitors by hour for two lab sites, shown as Site A and Site B.

Meraki Scanning API data on Google Cloud: presence alerts for watchlisted devices,
plus Meraki-style location analytics (visitors, passersby, capture rate, dwell,
hourly, loyalty) in BigQuery and Looker Studio. It runs fully serverless and inside
the GCP free tiers. It rebuilds on current cloud services the Wi-Fi foot-traffic analytics of
One Smart, a startup co-founded by the author (2018–2022).

## Architecture (live since October 2026)

```
Cisco Meraki access points (2 sites)
   │ Scanning API push (v2 and v3), shared secret
   ▼
meraki_to_pubsub (Cloud Run / Cloud Functions gen2) ── validates and strips the secret, logs counts only
   ▼
Pub/Sub scanning-api-post
   ▼
osl-process-observations ── every device MAC hashed (HMAC-SHA256) before storage
   ├──▶ watchlisted device ──▶ Firestore presence ──▶ presence-events ──▶ signed webhook ──▶ alerts
   └──▶ every sighting ──▶ BigQuery location.sightings (400 days)
                               │
                               ▼
               BigQuery views: sessions, daily, hourly, loyalty,
               device classes (own equipment excluded), hourly anomaly baseline
                  ├──▶ Looker Studio report (private) + public demo copy (sites anonymized)
                  └──▶ osl-anomaly (keyed endpoint) ──▶ PRTG sensors
Cloud Scheduler: minute sweep ("no longer detected"), hourly unknown-device summary, hourly roll-up
PRTG also polls osl-heartbeat (pipeline health)
```

Highlights:

- **Data quality:** rule-based device classification excludes each venue's own always-on equipment
  (cameras, printers, IoT). On one site this removed about half of the "visitors".
- **Analytics in SQL:** sessionization, dwell-time bands, capture rate, first-time vs. returning
  visitors, and an 8-week same-weekday, same-hour anomaly score (median and IQR), all as BigQuery views.
- **Privacy by design:** hashed device IDs, secrets in Secret Manager, least-privilege service accounts,
  tokenized identifiers in this repo, and a public dashboard that shows anonymized sites and totals only.
- **Monitoring:** PRTG polls a heartbeat endpoint and the anomaly endpoint; slow responses were traced
  with per-request timing logs (all HTTP 200; cause: Pub/Sub publish latency).
- **Cost:** fully serverless, inside the GCP free tiers (about 1.1 GB per 400 days of sightings).

> This folder is a **section of the ONC HQ Lab hub** (`sections/location-scanning/`)
> and is also published as its own repository through `git subtree`. Identifying
> values (MACs, GCP project IDs, emails, endpoints) are replaced with `{{TOKENS}}`.
> Any sample data must be fabricated. Real bystander MACs or locations are never published.

## Status

Phase 1 has been live and verified since 2026-10-08 for two sites (ONC HQ and Quinta JoTe).
As of 2026-12-15: device classification (`v_device_profile`) excludes each site's own always-on equipment from every
metric; an hourly anomaly baseline (`v_unknown_anomaly`) is served by the keyed `osl-anomaly` function for PRTG; the
Looker Studio report (one page per site) is built and kept private, with a public demo copy that shows the sites as
Site A and Site B (2026-12-15); the slow-POST item (L3) is closed. Still to do:
phase 2 (alerts to a phone channel) and the Splunk feed.
See [`src/PROJECT-STATUS.md`](src/PROJECT-STATUS.md), which is the source of truth.

## Layout

`src/` is the deployable code folder (`onesmart-location/`), kept with its own file names so it can
be bundled and deployed as-is.

| Path | What it is |
|---|---|
| `src/PROJECT-STATUS.md` | Current status, architecture, retention, verification log, open items |
| `src/README.md` | How phase 1 works: functions, schemas, commands (the project's `phase1-presence-alerts-analytics.md`) |
| `src/LOOKER-STUDIO-LAYOUT.md` | Looker Studio report guide (one page per site) |
| `src/FINDINGS-2026-10-01.md` | Audit findings, hardening, and the v3 switch at Quinta JoTe |
| `src/receiver/` | Hardened `meraki_to_pubsub` receiver |
| `src/functions/` | `osl-*` Cloud Functions (`core.py` parses v2 and v3) |
| `src/bigquery/` | Table schemas and views (`v_sessions`, `v_daily`, `v_hourly`, `v_loyalty`) |
| `src/deploy/deploy.sh` | Deploy script (run in Cloud Shell) |
| `src/tests/` | Unit tests for `core.py` |
| `src/tools/` | `device_profile.py`, `watchlist.py`, `meraki_location_audit.py`, `gcp_discovery.sh`, `firestore_strip_secret.py` |
| `docs/splunk-feed.md` | Splunk feed data contract (correlation layer, not built) |
| `docs/meraki-api-task-resolution.md` | Meraki Dashboard API notes |
| `docs/homelab-handoff.md` | What the ONC HQ Lab hub knew at the split (2026-09-09) |
| `docs/cross-project-update.md` | Facts this section published back to the hub (`CROSS-PROJECT-UPDATE.md` locally) |
| `claude/` | Instructions for the Claude Project tied to this section |
| `CHANGELOG.md` | Every change to this section |

**Deploying from this repo:** the `SITES` MAC list in `src/deploy/deploy.sh` is tokenized. From the hub,
run `python3 tools/sanitize.py reveal sections/location-scanning/src /tmp/osl-deploy` and deploy that
copy. Never commit the revealed copy.

## Interface with the hub

The same physical Meraki APs at the lab sites feed this pipeline. The hub documents
those devices and the network side in `docs/integrations/location-scanning.md`.
Everything about the cloud pipeline lives here.
