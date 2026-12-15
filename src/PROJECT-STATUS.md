# One Smart Location and scanning: project status

**As of 2026-12-14.** GCP project `{{GCP_PROJECT_ID}}` ("{{GCP_PROJECT_NAME}}"), region `us-central1`, owner {{OWNER_EMAIL}}.

**Status: phase 1 is live and verified end to end.** Presence alerts and Meraki-style statistics run for two sites; device profiles and classes (13a) and the own-equipment exclusion (item 2) are live since 2026-12-12; PRTG polls `osl-heartbeat`. Hub requests L1–L4 are all closed (L3 accepted 2026-12-14, item 10). Next: the Looker Studio report (13b endpoint live 2026-12-14; PRTG sensors with the hub), phase 2 (phone alert channel); the Splunk feed (item 8) after the hub's MX syslog feed.

**Change 2026-10-09:** the Quinta JoTe wireless network was switched from Scanning API **v2 to v3** so that phones that never connect (randomized MACs) are reported. ONC HQ stays on v2 until Quinta JoTe is verified. See section 5b.

**Change 2026-12-07 (hub interface change):** the Meraki networks were combined, one per site: **ONC HQ** and **QUINTA JOTE**. The network IDs are new; receivers, API versions and the shared secret carried over. Docs use the new names throughout, including for events before that date.

---

## 1. What it does

| Capability | Status |
|---|---|
| Meraki Scanning API → GCP ingestion (secret-validated) | Live since before 2026-09; hardened 2026-10-01 |
| Alerts: watchlist MAC **detected** / **no longer detected** (10 min) per site | Live 2026-10-08, verified |
| Alerts: hourly **unknown-device summary** per site (counts only) | Live 2026-10-08, verified |
| Statistics in BigQuery: visitors, passersby, capture rate, dwell, hourly, loyalty (Meraki rules) | Live 2026-10-08 |
| Loyalty with full 30-day look-back across the whole 400-day window | Live 2026-10-08 |
| Looker Studio report, one page per site | **Built 2026-12-14:** report "One Smart · Location Analytics" (owner Jores, private until shared), pages ONC HQ and Quinta JoTe; see LOOKER-STUDIO-LAYOUT.md ("As built") |
| Alerts to phone (Telegram / email / WhatsApp / n8n) | Phase 2, channel not chosen yet |
| Scanning API v3 at Quinta JoTe (randomized / unconnected phones reported) | Live 2026-10-09, verified; first randomized sighting pending |
| `tools/device_profile.py`: who is in range now, client identity (Meraki API), 30-day behaviour per device | Added 2026-10-09 |

## 2. Sites (AP/device MAC → site)

| Site | Devices |
|---|---|
| **ONC HQ** | Rancho AP `{{MAC_AP_RANCHO}}`, Aparta AP `{{MAC_AP_APARTA}}`, ONCHQ FW `{{MAC_FW_ONCHQ}}` |
| **Quinta JoTe** | Quinta JoTe FW `{{MAC_FW_QUINTAJOTE}}`, AP Pool JoTe `{{MAC_AP_POOL_JOTE}}` |

Scanning API version per Meraki network: **ONC HQ v2**; **QUINTA JOTE v3** (since 2026-10-09, same Post URL and secret, radio type WiFi). Scanning on the Quinta JoTe FW (Z3, `{{MAC_FW_QUINTAJOTE}}`) is a setting of that same combined network and is still **off** (confirmed 2026-10-09) because the FW is not serving Wi-Fi for now, so all Quinta JoTe sightings come from AP Pool JoTe. If Wi-Fi is enabled on the FW later, turn scanning on there with the same Post URL and secret, on **v3**.

These are configured with the `SITES` environment variable. Adding a site means adding its MACs and redeploying; no code changes are needed.

## 3. Architecture (as deployed)

```
Meraki Scanning API (networks: ONC HQ v2 · QUINTA JOTE v3 since 2026-10-09; 5 devices, 2 sites)
   │ POST, shared secret (Secret Manager: meraki-scanning-secret)
   ▼
meraki_to_pubsub (Cloud Function)  — validates secret, strips it, logs counts only
   ▼
Pub/Sub topic scanning-api-post
   ├─► pubsub_to_firestore → Firestore MerakiObservation (1 doc, latest post only; legacy)
   └─► osl-process-observations
          ├─ watchlist MAC → Firestore presence/{site}_{mac} → Pub/Sub presence-events
          └─ every sighting (hashed MAC) → BigQuery location.sightings
Scheduler: osl-sweep (every min) → "no longer detected"
           osl-unknown-summary (hourly) → unknown-device counts
           osl-daily-rollup (hourly :10) → BigQuery location.visitor_days
presence-events → osl-deliver-webhook (signed HMAC) → osl-alert-sink → Firestore alerts/ + log "[ALERT] …"
BigQuery views v_sessions / v_daily / v_hourly / v_loyalty → Looker Studio
```

## 4. Data retention (target: always under the free tiers)

| Data | Where | Kept |
|---|---|---|
| Sightings (hashed MAC, signal, time, site, AP) | BigQuery `location.sightings` | 400 days |
| Visitor days (feeds loyalty) | BigQuery `location.visitor_days` | 430 days |
| Graph figures | BigQuery views (computed, not stored) | n/a |
| MAC alert history | Firestore `alerts/` (TTL on `expireAt`) | 400 days |
| `[ALERT]` log lines | Cloud Logging | 30 days |

The longest range Looker Studio can show is **400 days**. Loyalty's `history_complete` flag becomes true from **2026-11-05**.

Storage measured on 2026-10-08: about 100 bytes per sighting and about 26,500 sightings a day (night hours) → about **1.1 GB per 400 days**. That's well under the free 10 GB. Re-check after a full week; daytime volume will be higher.

**Re-checked 2026-12-10 (65 days of data, BigQuery console → table Details):** `location.sightings` 1,787,749 rows in 65 daily partitions, **177.88 MB** logical (12.76 MB physical, compressed); about 27,500 sightings and 2.7 MB a day, about 100 bytes per row. `location.visitor_days` 1,408 rows, 68.94 KB. Projection for the full 400-day window: about **1.1 GB**, confirming the 2026-10-08 estimate and staying about 9× under the free 10 GB. Next re-check: when the window first fills (2027-11) or if a site or a 3rd AP is added.

## 5. Security and privacy

- **Secret rotation, done 2026-10-01:** the Meraki secret was rotated from 8 to 32 characters, set on all Meraki networks, and the old one removed.
- **Secret no longer leaks:** it no longer reaches Pub/Sub, Firestore or the logs.
- **MAC addresses:** BigQuery stores only HMAC-SHA256-hashed MACs (salt in Secret Manager). Raw MACs exist only for watchlisted devices whose owners consented.
- **Alerts:** signed with HMAC and checked by the receiving function.
- **Watchlist:** needs a fixed MAC (private Wi-Fi address off). The first device is "Jorge phone".

## 5b. Scanning API v2 vs v3 (finding 2026-10-09)

- Two phones stayed at Quinta JoTe for 4+ hours without connecting to the Wi-Fi and left **no record at all**. In 7 days, `location.sightings` held **zero** randomized MACs at either site (ONC HQ 108 devices, Quinta JoTe 4, all non-randomized). Our pipeline does not drop them.
- Cause, per Meraki's MAC randomization doc: randomized MACs are **excluded from Scanning API v2 output** and from Dashboard Location Analytics. **v3 includes them** (coordinates still need 3 APs; presence and RSSI work with 1–2).
- Android keeps a persistent randomized MAC per connected network; iOS 18 "Fixed" likewise. A phone that never connects still probes with frequently changing random MACs, so on v3 a long stay appears as several short anonymous entries, not one visitor.
- The 4 devices at Quinta JoTe on v2 are Wyze cameras (connected 24/7). They currently count as "visitors" and inflate that site's statistics.
- No code change was needed: `core.parse_payload()` already parses v3 (`latestRecord.nearestApMac` maps to the site). Visitor/passerby views and the hourly unknown summary still exclude randomized MACs on purpose (Meraki rules); randomized rows are stored hashed like all others.
- Rollback: set the Quinta JoTe Post URL back to V2 in Dashboard (one click).

## 6. Verification log

| When (UTC) | Check | Result |
|---|---|---|
| 2026-10-01 05:05 | Receiver hardened, all POSTs 200, no secret in Pub/Sub | ✔ |
| 2026-10-01 05:29 | All Meraki networks on new secret, only 200s | ✔ |
| 2026-10-08 03:44 | Phase 1 deployed (5 functions, BigQuery, scheduler) | ✔ |
| 2026-10-08 03:50 | Sightings flowing for both sites, no errors | ✔ |
| 2026-10-08 03:59 | `DETECTED Jorge phone at ONC HQ` | ✔ |
| 2026-10-08 04:00 | Hourly summaries (ONC HQ 30, Quinta JoTe 4) | ✔ |
| 2026-10-08 04:21 | `LEFT Jorge phone from ONC HQ after 10.5 min` | ✔ |
| 2026-10-08 07:53 | Loyalty rollup + alert TTL deployed; visitor_days filled | ✔ |
| 2026-10-08 08:08 | 4,972 sightings in 4.5 h; storage on track | ✔ |
| 2026-10-09 ~23:30 | v2 audit: 0 randomized MACs in 7 days at both sites; Quinta JoTe = 4 Wyze cameras only | ✔ (finding) |
| 2026-10-09 ~18:05 | QUINTA JOTE switched to Scanning API v3 | ✔ |
| 2026-10-09 18:30 | v3 confirmed: rows with no signal (v2 marker) was 100% every hour before, 16 of 60 in the 18:00 hour (the minutes before the switch); receiver 164/164 POSTs = 200 | ✔ |
| 2026-10-09 | QUINTA JOTE, FW (Z3) setting: Location and scanning confirmed deactivated (no Wi-Fi on the FW) | ✔ (noted) |
| 2026-10-10 00:22 | Quinta JoTe on Scanning API v3: 184 sightings/h, all matched to the site; ONC HQ (v2) 1,091/h | ✔ |
| 2026-12-09 | Network combine of 2026-12-07: no burst of `mac.detected` for "Jorge phone" (alerts 2026-12-06 to 12-09 are ordinary detected/left pairs). Presence state is keyed by site + MAC, not `networkId`, so none is expected | ✔ |
| 2026-12-09 | Receiver latency, last 48 h: 4 POSTs took 0.8 s or more (0.84, 1.12, 1.14, 2.22 s), none of them at an instance start; the POSTs around the 2.22 s one took 43–180 ms. No warnings or errors logged | ⚠ see open item 10 |
| 2026-12-09 20:35 (CR) | Receiver revision `meraki-to-pubsub-00004-qt7` live (1 vCPU, concurrency 8); first POSTs all 200 in 58–204 ms | ✔ |
| 2026-12-10 | Stale n8n receiver removed from ONC HQ; each network now lists only `meraki_to_pubsub` (ONC HQ v2, QUINTA JOTE v3) | ✔ |
| 2026-12-10 23:57 UTC | `osl-heartbeat` revision `osl-heartbeat-00001` deployed; first reply `ok: true`, ONC HQ 0.7 min, Quinta JoTe 2.7 min | ✔ |
| 2026-12-10 18:15 (CR) | L3 interim: Cloud Run 1 POST ≥ 0.8 s (cold start), 0 non-200 since the change; Meraki errors ONC HQ 5 (4 right after the deploy), QUINTA JOTE 1 | ⚠ partly fixed |
| 2026-12-10 | Storage re-check: sightings 1.79 M rows / 177.88 MB in 65 days, visitor_days 68.94 KB; projected about 1.1 GB per 400 days | ✔ |
| 2026-12-11 18:55 (CR) | L3 final check (46 h): Cloud Run 6 POSTs ≥ 0.8 s (5 warm at ~1.05 s, 1 cold start); Meraki errors ONC HQ 6, QUINTA JOTE 4; not fixed by the CPU change | ✘ |
| 2026-12-11 19:13 (CR) | Receiver revision `meraki-to-pubsub-00005-rax` (timing logs) live: config, env and secret unchanged, GET 200, POSTs 200, timing lines present | ✔ |
| 2026-12-14 | L3 timing logs (2.7 days): 32 POSTs ≥ 800 ms, 31 in one burst 2026-12-11 20:15–21:08 CR; time is all `publish_wait` (Pub/Sub ack); recommendation: accept | ✔ (finding) |
| 2026-12-14 17:30 (CR) | L3 decision: Jores accepts the occasional slow 200s; timing log stays on (revision 00005); hub L3 and claim W2 closed | ✔ closed |
| pending | First `randomized=true` row at Quinta JoTe (needs an unconnected phone near the Pool AP) | ⏳ re-check within 24 h |

## 7. Open items and next steps

1. **v3 at Quinta JoTe (format verified 2026-10-09):** still to confirm the first `randomized=true` row; check with the hourly `rssi_dbm IS NULL` / `randomized` query or `python3 device_profile.py now --site "Quinta JoTe" --minutes 15` shows `randomized=true` rows; receiver request logs show only 200s (`gcloud logging read 'httpRequest.requestMethod="POST" AND resource.labels.service_name="meraki-to-pubsub"'`). Note: the receiver's `logging.info` "version=" line is not emitted (root logger at WARNING); fix with `logging.getLogger().setLevel(logging.INFO)` at next redeploy. Re-check storage after 24 h. If good, switch ONC HQ to v3.
2. ~~Own-equipment exclusion list.~~ **Done 2026-12-12 17:51 (CR):** new view `v_own_equipment` (devices classed `infrastructure` by `v_device_profile`, item 13a); `v_sessions` (and so `v_hourly`), `v_daily` and `v_loyalty` leave them out. `osl-daily-rollup` still writes them to `visitor_days`; `v_loyalty` drops them at read time, so no function redeploy was needed. The list follows the rolling 30-day profile, so it also applies to past days. Effect over the last 7 full days: ONC HQ devices seen 543 → 342, visitors 142 → 71, capture rate 0.26 → 0.21 (30 always-on devices, many of which logged a "visit" every day); Quinta JoTe seen 31 → 3, visitors 4 → 0 (its only "visitors" were its own 4 devices). Cost: a query over v_daily + v_hourly + v_loyalty + v_own_equipment read 107 MB. Still open: (a) the hourly `unknown_summary` (in `functions/main.py`) still counts these devices; filtering it needs a function redeploy; (b) a "nearby unconnected devices per hour" view (anonymous count of randomized MACs), waiting for the first randomized rows (item 1).
3. ~~Build the Looker Studio report.~~ **Done 2026-12-14:** "One Smart · Location Analytics", pages ONC HQ and Quinta JoTe (header, date range control defaulting to the last 7 days excluding today, site drop-down, 5 scorecards, proximity, engagement, loyalty, visitors by hour, footnote). Private to Jores; share as Viewer when wanted. Polish done 2026-12-14: data source fields renamed to friendly labels (Visitors, Passersby, Devices seen, Median dwell (min), Avg dwell (min), Date, Hour, Site, Loyalty; field IDs unchanged so the site control still filters all three sources) and canvas height trimmed 1650 → 1460 px.
4. Phase 2: choose a phone alert channel (Telegram, email, WhatsApp or n8n). It plugs into `presence-events` with no changes to detection.
5. Add more watchlist devices, with their owners' consent.
6. ~~Re-check storage after one week.~~ **Done 2026-12-10** (after 65 days): 177.88 MB, projected about 1.1 GB per 400 days; see §4.
7. Later:
   - Scanning API v3 plus a 3rd AP per site, for positions and heatmaps.
   - Customer onboarding through the Meraki API (OAuth).
   - A web app for external users.
   - Retire or fix the legacy `pubsub_to_firestore` writer.
8. **Splunk feed — correlation layer (approved 2026-10-14; role decided 2026-12-12; data contract: `docs/splunk-feed.md`).** BigQuery stays the system of record and the engine for item 13 (profiles, anomalies, routines for IoT automation). Splunk does not repeat that analysis: it receives `osl:sighting` events (one per observation, MACs re-hashed with `osl-splunk-salt`, no IPs or coordinates) and `osl:anomaly` events (results of 13b), so presence can be correlated with MX syslog and Windows/Linux logs on the lab Splunk VM. Transport: pull subscription `osl-splunk-lab` (expiration never, 7-day retention) → puller on the splunk VM → local HEC, index `osl`. Splunk Free (no login, no alerts); nothing in production depends on it. Order: after 13a; the hub's MX syslog feed (Phase 1b) comes first because correlation needs it.
9. **Public GitHub repo: live** at `github.com/jorescal/one-smart-location` since 2026-10-15. It is this section, published from the ONC HQ Lab hub with `tools/sync.sh push location-scanning` (git subtree) after the sanitizer passes; identifying values are `{{TOKENS}}`, and tests use only fabricated data (RFC 7042 documentation MACs). Last sync 2026-12-10. Rule unchanged: never publish real bystander MACs or locations.
10. **Slow receiver responses (hub L3): closed 2026-12-14 — accepted (Pub/Sub publish latency, all HTTP 200); the per-POST timing log stays on to catch a change.** History: CPU change did not fix it (checked 2026-12-11, 46 h after the change). `meraki_to_pubsub` now runs as one long-lived instance (no instance start on 2026-12-11), yet Cloud Run logged 5 POSTs of 0.9–1.06 s that day (plus 1 cold start of 1.97 s right after the deploy); all returned 200. Meraki errors since the change: ONC HQ 6 (4 in the 90 min after the deploy, incl. one HTTP 500 and one timeout that never reached the container; then 2026-12-10 08:15 and 2026-12-11 12:03), QUINTA JOTE 4 (about 2 a day, the same as before). Baseline was 4 slow POSTs in 48 h, so the rate is unchanged. The steady ~1.05 s on a warm instance points to a fixed delay inside the request (most likely the Pub/Sub publish, e.g. a retry or reconnect), not CPU. **2026-12-11 19:13 (CR): timing logs deployed** (revision `meraki-to-pubsub-00005-rax`, same code path and config; one stdout JSON line per POST, `jsonPayload.message="meraki_post timing"`, with `parse/validate/encode/publish_submit/publish_wait/total_ms`, no MACs; severity WARNING when total ≥ 800 ms). First samples: total about 58 ms, almost all of it `publish_wait`. Review after 24–48 h, then decide between (a) instance-based billing with a background publish, (b) a publisher retry/timeout setting, or (c) accepting a few slow 200s a day. 1 vCPU / concurrency 8 is kept (no harm, still within the free tier).
    - **Timing-log result (reviewed 2026-12-14, ~2.7 days, about 9,900 POSTs on one long-running instance):** 32 POSTs ≥ 800 ms, all HTTP 200. **31 of them in one 53-minute burst on 2026-12-11 20:15–21:08 (CR)**, then 1 (2026-12-14 02:29). In both cases checked, the time is all `publish_wait` (Pub/Sub acknowledging the publish): 1,195 of 1,196 ms and 1,071 of 1,072 ms; parse, validate, encode and submit together < 1 ms. **Cause: occasional Pub/Sub publish latency, clustered in episodes; not our code, CPU or cold starts.** Outside the burst: about 1 slow POST per 10,000.
    - **Recommendation: accept — accepted by Jores 2026-12-14.** No data is lost (all 200; Meraki only logs a "slow" error), and the remaining options cost more than they fix: replying before the publish is confirmed needs instance-based billing and risks losing posts; a publisher retry/timeout setting can't make Pub/Sub answer faster. Keep the timing log (≈ 4,000 small lines a day, inside the free logging allowance) so the next episode is visible. Meraki's own error lists were not re-checked on 2026-12-14 (dashboard session expired).
11. **Stale n8n receiver (hub L1): removed 2026-12-10.** A stale n8n receiver (v2, never posted successfully) was deleted from ONC HQ. Checked after a reload: `meraki_to_pubsub` is the only receiver on ONC HQ (v2) and on QUINTA JOTE (v3).
12. **Pipeline heartbeat for PRTG (hub L4): live since 2026-12-10.** PRTG **polls** the function `osl-heartbeat` instead of receiving a push: PRTG is internal only, and a push from GCP would need an inbound opening in the lab. Public GET (URL: `gcloud functions describe osl-heartbeat --gen2 --region=us-central1 --format='value(serviceConfig.uri)'`), returns `{"ok": …, "ageMinutes": {site: minutes}}` from the newest `location.sightings` row per site; ages only, no MACs or counts; cached 60 s, max 1 instance. `ok` is false when any site is silent for more than 30 min. Hub side: a REST Custom v2 sensor (`$.ok` = true, every 5 min). No push sensor or token needed. Redeploy with `deploy/deploy_heartbeat.sh`.
13. **Device patterns for analytics and IoT automation (agreed 2026-12-12; 13a deployed 2026-12-12).** Patterns are found in BigQuery, where the data is; PRTG only gets a few per-site numbers (not one sensor per device: no pattern analysis there, and it would cost a sensor licence each).
    - **13a. Device profiles and classes (first).** One view, one row per hashed MAC per site: first/last seen, days present in the last 30, hour-of-week map, median dwell, preferred AP, RSSI band. Rule-based classes: infrastructure (present 24/7: cameras, APs), resident, regular visitor, occasional visitor, passerby. Delivers item 2 (own-equipment exclusion list). Builds on `tools/device_profile.py`. **Deployed 2026-12-12 17:22 (CR):** `v_device_profile` in `bigquery/views.sql` (30-day window; thresholds in its `params` CTE). Tuned on real data the same day: infrastructure needs 5 days (was 7, so a new camera is excluded within a week) and also covers always-on devices at weak signal (≥ 160 of 168 weekday-hour slots, ≥ 55 % of hours, mostly not on our Wi-Fi). Result: ONC HQ 30 infrastructure (cameras, printer, IoT), about 18 resident, 16 regular visitors, the rest occasional or passersby; Quinta JoTe 4 infrastructure. No randomized MACs at either site yet (see item 1). Each read scans about 128 MB (free tier 1 TB/month); materialize it as a scheduled table if Looker Studio reads it often. Check: `SELECT site, device_class, class_confident, COUNT(*) n FROM location.v_device_profile GROUP BY 1,2,3`. Used by the exclusion list (item 2, done 2026-12-12).
    - **13b. Per-site baseline and anomalies.** Usual unknown-device count per hour of the week; flag hours far outside it. Expose 2–3 numbers per site (unknown now, usual for this hour, anomaly score) through an endpoint like `osl-heartbeat` for about 6 PRTG sensors. New PRTG sensors are a hub change (D19). **BigQuery part deployed 2026-12-14 17:45 (CR):** `v_unknown_hourly` (unknown devices per site per clock hour, last 63 days, empty hours filled; unknown = not watchlisted, not randomized, not own equipment; `data_ok` FALSE when the site sent nothing that hour) and `v_unknown_anomaly` (last 14 days; usual = median of the same weekday-hour over the previous 8 weeks, quartiles as the usual range; robust score = (now − usual) / max(IQR/1.349, √usual, 1); `anomaly` high/low at |score| ≥ 3 and ≥ 3 devices from usual; no score for the running hour, no-data hours or < 3 baseline weeks). Tested on fabricated data, then on real data: ONC HQ 336 hours scored, 1 high (Sat 2026-12-12 19:00, 21 unknown vs usual 9, score 3.2), median score −0.27, p99 2.4; Quinta JoTe has almost no unknown devices (average 0.0), 3 no-data hours. A read scans about 112 MB (4 s), so the PRTG endpoint must cache per completed hour (about 80 GB/month, not the ~1 TB/month of re-querying every 5-minute poll). **Endpoint live 2026-12-14 18:19 (CR):** Cloud Function `osl-anomaly` (same settings and service account as `osl-heartbeat`; deploy/redeploy with `src/deploy/deploy_anomaly.sh`). GET with header `X-OSL-Key` (secret `osl-anomaly-key`; `?key=` also accepted); counts and scores only, no MACs; recomputed once per completed hour (5 min after the hour), max 1 instance. Reply: `{ok, hourStart, sites: {site: {unknownNow, unknownUsual, usualLow, usualHigh, score, anomaly, flag, baselineWeeks, dataOk}}}`; `?format=prtg&site=…` gives PRTG "HTTP Data Advanced" JSON. First check (hour 17:00 CR): ONC HQ 13 unknown, usual 13, flag 0; Quinta JoTe 0/0; no key → 403. **Waiting on the hub:** 2 PRTG REST Custom v2 sensors (one per site; channels `$.sites['<site>'].unknownNow`, `.unknownUsual`, `.flag` with Warning beyond ±0.5). Next for 13b: the Splunk `osl:anomaly` events read the same view (item 8).
    - **13c. Routines for automation (watchlisted, consented devices only).** Arrival/departure windows per weekday; early actions and "unusual absence". Trigger stays `presence-events`; a bridge to the lab MQTT broker (like the radiation sensor's gcp-bridge, reversed) lets Home Assistant / Node-RED act. Hub change (broker user/topics).
    - Limits: never-connecting phones rotate MACs (countable, not trackable over days); 1–2 APs per site give presence, not position; per-person routines only for consented devices; everything else stays hashed or aggregated. BigQuery ML (clustering, hourly forecasting) only after the rules prove insufficient.

## 8. Where things are

| Item | Location |
|---|---|
| Public repo (sanitized, synced from the hub) | `github.com/jorescal/one-smart-location` |
| Source of truth (tokenized) | ONC HQ Lab hub, `sections/location-scanning/` |
| Local copy with real values, for deploying | `onesmart-location/` in the "Location and scanning" folder (refreshed from the hub 2026-12-10) |
| How it works, retention, commands | `onesmart-location/README.md` (project: `claude/phase1-presence-alerts-analytics.md`) |
| Findings and change log | `onesmart-location/FINDINGS-2026-10-01.md` (project: `claude/gcp-findings-2026-10-01.md`) |
| Looker Studio guide | `onesmart-location/LOOKER-STUDIO-LAYOUT.md` (project: `claude/looker-studio-layout.md`) |
| Status deck | Artifact "One Smart Location — Status & Roadmap" |
| Hardened receiver code | `onesmart-location/receiver/` |
| Device identity + behaviour tool (read-only, runs in Cloud Shell) | `onesmart-location/tools/device_profile.py` |
