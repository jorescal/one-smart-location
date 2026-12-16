# Changelog: location-scanning

Format: `YYYY-MM-DD [origin] summary`. Origin is `hub` (edited inside ONC HQ Lab),
`section` (edited in this repo or its Claude Project) or `import`.

- 2026-12-15 [hub] `README.md`: public demo dashboard link, architecture diagram and highlights at the top (portfolio presentation, same style as radiation-sensor); status mentions the public demo copy. Docs only.
- 2026-12-15 [section] `README.md` status brought up to date (13a, item 2, 13b, Looker report, L3 closed). Nothing deployed.
- 2026-12-14 [section] Item 3 polish: Looker Studio field labels renamed in all three data sources and canvas height trimmed to 1460 px. `src/LOOKER-STUDIO-LAYOUT.md` "As built" table and `src/PROJECT-STATUS.md` item 3 updated. Nothing deployed.
- 2026-12-14 [section] Item 3: Looker Studio report "One Smart · Location Analytics" built (pages ONC HQ and Quinta JoTe). `src/LOOKER-STUDIO-LAYOUT.md` gains an "As built" section (site drop-down control instead of page filters, hourly freshness, renamed dwell fields); `src/PROJECT-STATUS.md` item 3 marked done.
- 2026-12-14 [section] `osl-anomaly` deployed (secret `osl-anomaly-key` created) and tested: no key → 403, keyed reply OK for both sites. `src/PROJECT-STATUS.md` item 13b updated. Hub interface change: new D24, PRTG sensors to add.
- 2026-12-14 [section] New `src/deploy/deploy_anomaly.sh`: deploys only `osl-anomaly` with `osl-heartbeat`'s settings (one short Cloud Shell command).
- 2026-12-14 [section] Item 13b endpoint: new function `anomaly` (`osl-anomaly`) in `src/functions/main.py` with helpers `anomaly_hour`, `anomaly_reply`, `prtg_anomaly` in `src/functions/core.py` (3 new tests). GET with header `X-OSL-Key` (secret `osl-anomaly-key`); per-site unknown now, usual, score, anomaly and numeric `flag` (1/0/−1, for PRTG REST Custom v2) for the latest complete hour, plain JSON or PRTG "HTTP Data Advanced" format; recomputed once per completed hour. `src/deploy/deploy.sh` creates the secret and deploys it.
- 2026-12-14 [section] Item 13b (BigQuery part): new views `v_unknown_hourly` and `v_unknown_anomaly` in `src/bigquery/views.sql` (per-site unknown-device count per hour, hour-of-week baseline over 8 weeks, robust anomaly score). Deployed and checked on real data (ONC HQ: 1 high hour in 14 days). PRTG endpoint and sensors not built yet. `src/PROJECT-STATUS.md` item 13b updated.
- 2026-12-14 [section] L3 closed: Jores accepted the occasional slow responses (Pub/Sub publish latency, all HTTP 200); timing log stays on (revision 00005). `src/PROJECT-STATUS.md` item 10, status line and verification log updated. Nothing deployed.
- 2026-12-14 [section] L3 timing-log review: 32 slow POSTs in ~2.7 days (31 in one 53-minute burst on 2026-12-11), all HTTP 200; the time is all spent waiting for Pub/Sub to acknowledge the publish. Recommendation: accept and keep the timing log (item 10). Nothing deployed.
- 2026-12-12 [section] Item 2: own equipment excluded from the analytics. New view `v_own_equipment` (infrastructure devices from `v_device_profile`); `v_sessions`, `v_daily` and `v_loyalty` leave them out (`v_hourly` through `v_sessions`). `v_device_profile` and `v_own_equipment` now sit at the top of `src/bigquery/views.sql` so `deploy.sh` creates them first. Deployed; last 7 days at ONC HQ: visitors 142 → 71, capture rate 0.26 → 0.21. `src/PROJECT-STATUS.md` item 2 updated.
- 2026-12-12 [section] Item 13a: new view `v_device_profile` in `src/bigquery/views.sql` (one row per hashed MAC per site, last 30 days: presence, hour-of-week map, sessions/visits, dwell, preferred AP, RSSI band; rule-based `device_class` infrastructure / resident / regular_visitor / occasional_visitor / passerby, plus `class_confident`). Deployed to BigQuery `location` and tuned on real data (infrastructure: 5 days; plus an always-on weak-signal rule). `src/PROJECT-STATUS.md` item 13a updated.
- 2026-12-11 [hub] `README.md` status: current state as of 2026-12-11 (PRTG polls `osl-heartbeat`, receiver timing logs while the latency fix is chosen, Looker Studio and phase 2 still to do).
- 2026-12-11 [hub] `claude/project-instructions.md`: coordination protocol (read the hub's docs/coordination/ change log, dependency register and claims; check before changing anything shared; send change rows back as a hub interface change). These are the project's first custom instructions.
- 2026-12-12 [section] Splunk role refined: correlation layer, not a second analytics copy. New `docs/splunk-feed.md` (data contract: `osl:sighting`, `osl:anomaly`, transport, privacy, volume); item 8 updated. Lab-wide pattern and a proposal to radiation-sensor recorded in the hub.
- 2026-12-12 [section] Decision: BigQuery does the real work (item 13, routines for IoT automation); Splunk is an optional CV copy on Splunk Free after 2026-12-14 (item 8 updated). Hub interface change recorded in `docs/coordination/`.
- 2026-12-12 [section] Plan: open item 13 (device profiles and classes, per-site anomaly baseline for PRTG, routines for IoT automation) added to `src/PROJECT-STATUS.md`. Nothing built yet.
- 2026-12-11 [section] Receiver: per-POST timing log added to `src/receiver/meraki_to_pubsub/main.py` (durations and counts only) and deployed as revision `meraki-to-pubsub-00005-rax` (rollback: `meraki-to-pubsub-00004-qt7`). Hub interface change: none beyond the coordination log rows.
- 2026-12-11 [section] L3 final check: the CPU change did not fix the slow responses (rate unchanged; warm-instance POSTs of ~1.05 s point to the Pub/Sub publish). Next step proposed in item 10 of `src/PROJECT-STATUS.md`; nothing deployed.
- 2026-12-10 [section] Storage re-check (open item 6) done: 177.88 MB after 65 days, projected about 1.1 GB per 400 days (free tier 10 GB). Item 9 updated: the public repo is live (since 2026-10-15). §8 lists the public repo, the hub and the local deploy copy.
- 2026-12-10 [section] L3 interim check: warm-instance slow responses gone; remaining Meraki-reported errors are cold starts or upstream of the container (ONC HQ 5, mostly right after the deploy; QUINTA JOTE 1). Final check after 2026-12-11 20:35 (CR). See item 10 in `src/PROJECT-STATUS.md`.
- 2026-12-09 [section] Hub requests L1–L4 (details: open items 10–12 in `src/PROJECT-STATUS.md`).
  L2 done: combined network names ("ONC HQ", "QUINTA JOTE") in `src/PROJECT-STATUS.md` and `docs/homelab-handoff.md`; no `mac.detected` burst found or expected, because presence is keyed by site + MAC.
  L3 changed: `meraki_to_pubsub` runs with 1 vCPU and concurrency 8; re-check `postErrors` after 48 h.
  L4 done 2026-12-10: new `osl-heartbeat` function (public GET, ages only), `deploy/deploy_heartbeat.sh` and tests; deployed, first reply `ok: true`. **Hub interface change:** PRTG polls it with a REST Custom v2 sensor, so no push sensor or token.
  L1 done 2026-12-10: a stale n8n receiver was removed from ONC HQ; only `meraki_to_pubsub` remains on each network.
- 2026-10-14 [hub] Planned lab consumer: Splunk via a new pull subscription `osl-splunk-lab` on `scanning-api-post` and a puller on the lab's Splunk VM (MACs re-hashed with a separate key `osl-splunk-salt`; `ipv4`/`ipv6`/`userId` dropped; no n8n). Added as open item 8 in `src/PROJECT-STATUS.md`. Hub contract: `docs/integrations/location-scanning.md`. Nothing built yet.
- 2026-10-10 [import] Imported all 8 knowledge files from the Claude Project
  "One Smart Location and scanning" (export 2026-10-10). Identifying values tokenized.
  Code (`onesmart-location/`) is not yet imported; see `src/README.md`.
- 2026-10-10 [import] Imported the code from `~/Documents/Claud Projects/Location and scanning/onesmart-location/`
  into `src/` (22 files, without `__pycache__`), tokenized. The folder is newer than `onesmart-location-deploy.tgz`
  (2026-10-08), which lacks the receiver, `device_profile.py` and three other tools.
  To keep one file per topic, the project docs that duplicated `src/` files moved into `src/`:
  `project-status.md`→`src/PROJECT-STATUS.md`, `phase1-presence-alerts-analytics.md`→`src/README.md`,
  `looker-studio-layout.md`→`src/LOOKER-STUDIO-LAYOUT.md`, `gcp-findings-2026-10-01.md`→`src/FINDINGS-2026-10-01.md`.
  `tools/meraki_location_audit.py`→`src/tools/`. Conflicts: the local copies of `FINDINGS-2026-10-01.md` and
  `CROSS-PROJECT-UPDATE.md` lacked the 2026-10-09 v3 section; the Claude Project versions (newer) were kept.
