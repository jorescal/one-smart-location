# Splunk feed: data contract (location-scanning → lab Splunk)

Status: **designed 2026-12-12, not built.** Build order: after open item 13a (device profiles in BigQuery).
Hub side (VM, HEC, indexes, licence): ONC HQ Lab `docs/vms/splunk-vm-operational.md`.
Lab-wide pattern: ONC HQ Lab `docs/integrations/README.md`, "BigQuery + Splunk".

## Role

BigQuery is the system of record and the place where patterns and routines are learned (open item 13).
Splunk is the lab's **correlation layer**: it puts presence data next to the network and security logs
(MX syslog, Windows, Linux) for searching and investigation. Splunk never drives automation and has no
alerting (Splunk Free); alerts stay in PRTG and GCP. Nothing in production depends on this feed.

## Transport

```
Pub/Sub topic scanning-api-post (secret already stripped)
  → pull subscription osl-splunk-lab   (expiration: never; message retention 7 days; ack deadline 60 s)
  → puller container on the splunk VM  (outbound HTTPS only, subscriber-only service account)
  → HEC on the VM's Docker network     (index osl)
```

The pull design is the low-cost form of Google's Pub/Sub-to-Splunk pattern (no always-on Dataflow workers,
nothing exposed inbound). Subscription expiration **must be `never`**: idle subscriptions otherwise expire
after 31 days (happened to the radiation-sensor section on 2026-12-11).

## Event types

### `osl:sighting` — one event per observation (not one per Meraki post)

The puller normalises with the same parser as GCP (`functions/core.py` `parse_payload`), so Splunk and
BigQuery count the same things.

| Field | Source / rule |
|---|---|
| `time` | Observation time (epoch, UTC); HEC `time` |
| `site` | AP MAC → site, same mapping as `SITES` |
| `network_id` | Meraki network ID |
| `api_version` | `2` or `3` (ONC HQ on v2 omits never-connecting phones; QUINTA JOTE on v3 includes them) |
| `mac_hash` | HMAC-SHA256 with **`osl-splunk-salt`** (not GCP's `osl-mac-salt`), truncated like BigQuery |
| `randomized` | Locally administered bit, computed **before** hashing |
| `watchlist` | true for consented watchlist devices |
| `rssi_dbm`, `radio`, `nearest_ap` | Signal, band, AP MAC (shown as AP name through the lookup) |
| `ssid`, `manufacturer`, `os` | As Meraki reports them (v2) |

**Dropped:** `ipv4`, `ipv6`, `userId`, `lat`, `lng`, raw client MAC. With 1–2 APs per site the coordinates are
not real positions and would be bystander location data.

### `osl:anomaly` — results from BigQuery (open item 13b)

One event per site and hour that leaves the baseline: `site`, `hour_start`, `unknown_now`,
`unknown_usual`, `score`. Sent by the same puller from a small BigQuery query (or a Pub/Sub topic if 13b
publishes one). This is what Splunk correlates with MX security events.

## Volume and health

- About 27,500 sightings a day × ~300 bytes ≈ 10 MB/day, far below Splunk Free's 500 MB/day.
- The puller logs its lag (oldest unacked message age) and last successful HEC post.
- Daily completeness check: per-site counts in Splunk vs BigQuery `v_daily`.

## Splunk side (hub, recorded here for completeness)

Index `osl` (retention time + size cap set by the hub), sourcetype `osl:sighting` / `osl:anomaly` with
`time` as timestamp and hour/weekday evaluated in America/Costa_Rica, HEC token for this feed only, lookups
`osl_aps.csv` (AP → name, site), `osl_watchlist.csv` (Splunk hash → label, consented devices only) and later
`osl_device_classes.csv` (exported from 13a). Saved searches and dashboards only; no alerts.
