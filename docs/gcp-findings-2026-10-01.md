# GCP discovery findings — {{GCP_PROJECT_ID}} (2026-10-01)

Source: `gcp_discovery_report.txt` run in Cloud Shell by {{OWNER_EMAIL}}. All client data in the report was redacted.

## Existing pipeline (confirmed)

```
Meraki Scanning API v2 ──POST──► Cloud Function gen2 "meraki_to_pubsub" (us-central1)
                                   │  adds attributes origin=serverless-cmx, username=FredBloggs
                                   ▼  (Meraki "serverless-cmx" sample code)
                         Pub/Sub topic "scanning-api-post"
                                   │  Eventarc push subscription
                                   ▼  eventarc-us-central1-pubsub-to-firestore-395291-sub-298
                         Cloud Function gen2 "pubsub_to_firestore"
                                   ▼
                         Firestore collection "MerakiObservation" — one doc per POST, full body
```

| Question | Answer |
|---|---|
| GCP project | `{{GCP_PROJECT_ID}}` ("{{GCP_PROJECT_NAME}}"), region `us-central1` |
| Pub/Sub topic | `scanning-api-post` (only topic; one existing subscription) |
| Ingestion mechanism | GCP Cloud Functions gen2 — **not n8n** (no n8n found in this project) |
| Message content | Full Meraki POST body: `{version, secret, type, data}` |
| Scanning API version | **v2.0**, `type: DevicesSeen`, one message **per AP** (`data.apMac`), ~12 observations each |
| AP seen in sample | `{{MAC_AP_APARTA}}` (tag `recently-added`) — Rancho or Aparta still to confirm |
| Firestore stores `secret`? | **YES** — top-level `secret` field in every `MerakiObservation` doc. Secret is only **8 characters**. |
| Inbound webhook URL | URL of `meraki_to_pubsub` (command below) |
| Outbound alert webhook | Not in GCP — still needed |

## v2 data quirks handled in code

- `location.lat/lng/unc` can be the string `"NaN"` → stored as NULL.
- `rssi: 0` for associated clients → treated as "unknown RSSI, near" (not -95 dBm).
- `ipv4` has a leading `/` (e.g. `/10.x.x.x`) — not stored in BigQuery anyway.
- v2 sends one POST per AP, so the same client can arrive in two messages a minute; the presence state machine ignores duplicates/out-of-order sightings. In v2 `apMac` = the AP that heard the client, which is exactly what the one-site filter (`SITE_AP_MACS`) needs.

## Actions

1. **Rotate the Scanning API secret** (Meraki Dashboard → Network-wide → General → Location and scanning → POST URL secret) to 32+ random characters, and update it in `meraki_to_pubsub` at the same time.
2. **Stop storing it:** change `pubsub_to_firestore` to drop `secret` before writing (needs its source; see below).
3. **Clean old docs:** `tools/firestore_strip_secret.py` (dry run first, then `--apply`).
4. Consider moving the Meraki network to **Scanning API v3** later (better accuracy, randomized MACs handled). Code supports both. Don't point v2 and v3 at the same receiver.
5. Confirm whether `meraki_to_pubsub` **validates** the secret on each POST. If it doesn't, anyone with the URL can inject data.

## Update — receiver hardened (2026-10-01 05:05 UTC)

- `meraki_to_pubsub` revision `meraki-to-pubsub-00002` deployed: secret stripped before publish, no body logging, accepts `MERAKI_SECRET` (old) + `MERAKI_SECRET_NEXT` (new, Secret Manager `meraki-scanning-secret`).
- Verified: all Meraki POSTs return 200; a fresh Pub/Sub message has **no `secret`**.
- 05:13 UTC: old `MERAKI_SECRET` env var removed (revision `meraki-to-pubsub-00003`). Only the Secret Manager secret is accepted now. Verify no 401s.

## Finding — Firestore keeps only ONE document (no history)

`pubsub_to_firestore` builds the document id from `payload.deviceMac` + `payload.seenTime`. Scanning API v2 bodies have
neither field at the top level, so the id is always **`unknown_0`** and every message **overwrites the same document**.
Firestore therefore holds only the latest raw post, not a history. Consequences:

- There is no historical data to backfill statistics from. History starts when the new BigQuery pipeline is deployed.
- The stored secret problem resolves itself: the next write (now without `secret`) replaces the document entirely.
- Confirmed: `MerakiObservation` holds exactly **1** document, so no cleanup script is needed.
- Recommendation: keep `pubsub_to_firestore` as a "latest snapshot" or retire it; BigQuery (`location.sightings`) becomes the history store.

## Phase 1 deployed (2026-10-08 03:38–03:44 UTC)

- Functions (gen2, us-central1, runtime SA `osl-functions`): `osl-process-observations` (trigger: `scanning-api-post`),
  `osl-sweep-absences`, `osl-unknown-summary`, `osl-alert-sink`, `osl-deliver-webhook` (trigger: `presence-events`).
- Scheduler: `osl-sweep` every minute (UTC), `osl-unknown-summary` hourly (America/Costa_Rica).
- BigQuery: dataset `location`, table `sightings` (partitioned by day, 400-day expiry), views v_sessions/v_daily/v_hourly/v_loyalty.
- Secrets: `osl-mac-salt`, `osl-webhook-secret`, `osl-webhook-url` (= built-in sink).
- SITES: `ONC HQ` = {{MAC_AP_RANCHO}}, {{MAC_AP_APARTA}}, {{MAC_FW_ONCHQ}} · `Quinta JoTe` = {{MAC_FW_QUINTAJOTE}}, {{MAC_AP_POOL_JOTE}}.
- Note: the uploaded bundle was the previous build (aa4e5422cc14); the only differences from 60d60297772a are README/default
  text. SITES was passed on the command line, so the deployed configuration is correct.
- Verified 03:50 UTC: BigQuery receiving both sites (ONC HQ 163 sightings / 28 devices, Quinta JoTe 28 / 4 in 15 min), no function errors.
- Verified 04:00 UTC: watchlist device "Jorge phone" → `[ALERT] DETECTED Jorge phone at ONC HQ` (03:59:50); hourly summaries for both sites delivered (ONC HQ 30 unknown, Quinta JoTe 4). End-to-end path Meraki → alert sink confirmed.
- Verified 04:21 UTC: `[ALERT] LEFT Jorge phone from ONC HQ after 10.5 min` (last seen 04:10:17, sweeper fired ~11 min later). Presence state now `absent`.
- **Phase 1 acceptance: complete** — detected, no-longer-detected and hourly unknown summaries all verified end to end.
- Next: Looker Studio report per site (LOOKER-STUDIO-LAYOUT.md), then phase 2 (second alert channel, automations).

## Loyalty fix + alert retention deployed (2026-10-08 ~07:53 UTC)

- `visitor_days` table (430-day partition expiry), `osl-daily-rollup` hourly at :10 (Costa Rica), `v_loyalty` reads visitor_days.
  First rollup: ONC HQ 22 visitors (7 Oct) + 3 (8 Oct, classified weekly), Quinta JoTe 4 (7 Oct). `history_complete` true from 2026-11-05.
- Firestore TTL on `alerts.expireAt` (400 days) enabled.
- Storage measured: sightings 4,456 rows ≈ 0.0004 GiB (~100 bytes/row); visitor_days 29 rows.
  Rate ~27k rows/day (night hours) → ~1.1 GB per 400 days; even 4–5× higher daytime volume stays under 10 GiB.
  Re-check after one full week of data.

## Quinta JoTe switched to Scanning API v3 (2026-10-09)

- Quinta JoTe wireless network now posts **v3**; ONC HQ stays on **v2**. Both go to the same receiver URL, which is
  not Meraki's recommendation but works, because `core.parse_payload` branches on each post's `version`.
- Verified 2026-10-10 00:22 UTC (last hour): Quinta JoTe 184 sightings, ONC HQ 1,091, **0 without a nearest AP**,
  so v3 posts are matched to the site correctly (nearestApMac / strongest rssiRecord).
- v3 includes randomized MACs; statistics and unknown summaries already exclude them. Coordinates need 3+ APs
  hearing a client; Quinta JoTe has 1 AP + FW, so expect presence/RSSI without positions.
- Optional later: give v3 its own receiver URL (a second endpoint on the same function) to follow Meraki's guidance.
