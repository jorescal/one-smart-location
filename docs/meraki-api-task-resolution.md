> **Status update 2026-10-08:** every open item below is resolved. Item 1: the secret was rotated on 2026-10-01 and is held in Secret Manager. Item 2: ingestion is Cloud Functions, not n8n. Item 3: the topic is `scanning-api-post`; history now lives in BigQuery `location.sightings`. Item 4: phase 1 is live, with alerts plus Meraki-style analytics. Item 5: the network uses Scanning API **v2**, so 3 APs are only needed later, for positions. See `claude/project-status.md` for the current state.

# Location and Scanning — Task Resolution via the Meraki API

> Compiled 2026-09-25 from the project docs (`location-scanning-homelab-handoff.md`, `Meraki Location Analytics.pdf`, `ONC One Pager v2.pdf`) and the Cisco Meraki Developer Hub (developer.cisco.com/meraki). Endpoints were checked against the published docs on that date; none were called against your org.

## 1. What the documents say, in one paragraph each

- **Handoff doc:** Meraki Scanning API → webhook → GCP Pub/Sub → (Cloud Function or n8n, unconfirmed) → Firestore is already running for "Site A - wireless". Goal: a 100% cloud, externally-facing clone of Meraki's Location Analytics. Five open items (§5 of the handoff): ingestion source, Pub/Sub/Firestore names and schema, which mechanism is in use, product shape, and Validator rotation.
- **Meraki Location Analytics whitepaper:** defines the metrics you'd reproduce — **capture rate** (visitor = RSSI ≥ 15 opens a session, RSSI ≥ 10 keeps it, ≥ 5 min within 20 min), **engagement** (dwell time), **loyalty** (repeat visits; e.g. 2–6 visits/month = weekly), heatmaps (need ≥ 3 APs), and the privacy model (salted SHA1 of MAC truncated to 4 bytes, global opt-out, signage). Scanning API v3 needs ≥ 3 APs hearing a client for coordinates; otherwise only `nearestApMac`/`nearestApRssi`.
- **ONC One Pager:** the business case — MSME outlets as data-driven distribution points. Location analytics is the measurement layer for "Planning → Analysis → Transformation → Sustainable Growth" (foot traffic, capture rate, dwell time per outlet as the KPIs).

## 2. Meraki API surface relevant to this project

Base URL `https://api.meraki.com/api/v1`, auth `Authorization: Bearer <API key>` (or Meraki OAuth for third-party apps).

| Purpose | Method + path | operationId |
|---|---|---|
| Org-wide audit: which networks have analytics / Scanning API on, and their validator | `GET /organizations/{orgId}/wireless/location/scanning/byNetwork` | getOrganizationWirelessLocationScanningByNetwork |
| Read network scanning settings | `GET /networks/{networkId}/locationScanning` | getNetworkLocationScanning |
| Turn analytics / Scanning API on or off | `PUT /networks/{networkId}/locationScanning` — body `analyticsEnabled`, `scanningApiEnabled` | updateNetworkLocationScanning |
| Read receivers (URL, shared secret, validator, `validatedAt`, `successAt`, `errorAt`, `postErrors`) | `GET /networks/{networkId}/locationScanning/httpServers` (beta) | getNetworkLocationScanningHttpServers |
| Set receivers — `scanningApiVersion` 1/2/3, `radioType` WiFi/BLE, `httpServer.url`, `httpServer.sharedSecret` | `PUT /networks/{networkId}/locationScanning/httpServers` (beta) | updateNetworkLocationScanningHttpServers |
| Floor plans (corners, lat/lng, APs placed) for maps/heatmaps | `GET /networks/{networkId}/floorPlans` | getNetworkFloorPlans |

**Scanning API v3 receiver contract** (developer.cisco.com/meraki/scanning-api): `GET /` must return the validator string exactly; `POST /` receives `{version, secret, type: "WiFi"|"Bluetooth", data: {networkId, observations[]}}`. Each observation has `clientMac, ipv4, ipv6, userId, manufacturer, os, ssid, locations[], latestRecord`; each location has `lat, lng, x, y, floorPlanId, variance, rssiRecords[], nearestApTags, time`. HTTPS with a valid cert required; about one POST per network, per minute, per type (2–3 min in practice). Firmware R26+ (WiFi), R27.5+ (BLE). Don't point v2 and v3 at the same receiver.

## 3. Open items → how the API resolves them

| # | Open item (handoff §5) | Resolution | API-solvable? |
|---|---|---|---|
| 1 | **Credential rotation** | Correction to the handoff: the *validator* is only echoed back on `GET /` so Meraki can confirm the URL — low risk. The credential that authenticates POSTs is the **sharedSecret**. Rotate it with `PUT …/locationScanning/httpServers` (new `sharedSecret`), update the receiver's env/Secret Manager value in the same change, then confirm `successAt` moves forward and `errorAt` stays empty. I did not find an API call that regenerates the validator; do that in Dashboard if you still want it changed. | Yes (secret) / Dashboard (validator) |
| 2 | **Which ingestion mechanism is live (Cloud Function vs n8n)** | `GET …/locationScanning/httpServers` returns the exact `url` Meraki posts to. A `cloudfunctions.net` / `run.app` host = GCP function; an n8n host = n8n. `postErrors` / `errorAt` also shows whether it's healthy. | Yes |
| 3 | **Pub/Sub names + Firestore schema** | Names live in GCP, not Meraki (`gcloud pubsub topics list`, `gcloud pubsub subscriptions list`). The *schema* can be fixed from the v3 contract — see §4. | Partly (schema yes, names via gcloud) |
| 4 | **Product shape for external users** | Onboarding a customer is fully API-driven: customer grants OAuth/API key → `GET /organizations` → `GET …/scanning/byNetwork` → `PUT …/locationScanning` (enable) → `PUT …/httpServers` (your receiver URL + per-customer secret) → `GET …/floorPlans` for maps. Meraki does not expose its computed analytics (capture rate etc.) via the API that I found — you compute them yourself from raw observations using the whitepaper rules. That computation *is* the product. | Yes (onboarding); analytics = your code |
| 5 | **Location accuracy with current hardware** | New flag: the handoff lists **two APs** (Building 1, Building 2). v3 needs ≥ 3 APs hearing a client to produce `lat/lng/x/y`; with 2 you'll mostly get empty `locations[]` plus `nearestApMac/Rssi`. Presence, capture rate, dwell and loyalty still work (RSSI + time based); precise positions and heatmaps don't. Check which `scanningApiVersion` is set — GPS coords in the Firestore screenshot suggest v2 or AP-placement coordinates. | Verify via API |

## 4. Proposed Firestore schema (from the v3 contract)

```
networks/{networkId}
  name, orgId, timezone, floorPlans[]            # from Dashboard API
observations/{networkId}_{clientHash}_{minute}
  networkId, type (WiFi|Bluetooth), clientHash,  # never store raw clientMac
  time, nearestApMac, nearestApRssi,
  lat, lng, x, y, floorPlanId, variance,         # null when < 3 APs
  ssid, manufacturer, os
sessions/{networkId}_{clientHash}_{start}
  start, end, maxRssi, isVisitor, dwellMinutes    # capture rate / engagement
daily/{networkId}_{yyyy-mm-dd}
  passersby, visitors, captureRate, medianDwell,
  newVisitors, repeatVisitors, hourly[24]         # what the external dashboard reads
```

- Hash at ingestion: `SHA1(orgSalt + mac)` truncated, mirroring Meraki's own approach; drop `ipv4/ipv6/userId` unless there's a stated need.
- Visitor rule: session opens at RSSI ≥ 15 (≈ −80 dBm, since dBm = RSSI − 95), stays open at ≥ 10, visitor if ≥ 5 min seen within 20 min. Meraki v3 reports RSSI in dBm (e.g. −71), so convert thresholds: −80 dBm open / −85 dBm maintain.
- Retention to mirror Meraki: 3 months hourly, 1 year daily; raw observations shorter (e.g. 30 days).

## 5. Suggested next steps

1. Run the read-only audit script (`meraki_location_audit.py`) — it answers items 2 and 5 and shows receiver health, with secrets masked.
2. Rotate the shared secret (item 1) — the script prints the exact `PUT` body; it doesn't send it.
3. Pull Pub/Sub names with `gcloud` and paste the function/n8n source here (item 3).
4. Decide whether a third AP is in scope before building maps/heatmaps (item 5).
5. Build the aggregation job (sessions → daily) as the first real product component.

## Sources

- Meraki Dashboard API intro — https://developer.cisco.com/meraki/api-v1/introduction/
- Get / Update Network Location Scanning — https://developer.cisco.com/meraki/api-v1/get-network-location-scanning/ , https://developer.cisco.com/meraki/api-v1/update-network-location-scanning/
- Get / Update Location Scanning HTTP Servers — https://developer.cisco.com/meraki/api-v1/get-network-location-scanning-http-servers/ , https://developer.cisco.com/meraki/api-v1/update-network-location-scanning-http-servers/
- Org Wireless Location Scanning by Network — https://developer.cisco.com/meraki/api-v1/get-organization-wireless-location-scanning-by-network/
- Get Network Floor Plans — https://developer.cisco.com/meraki/api-v1/get-network-floor-plans/
- Scanning API v3 — https://developer.cisco.com/meraki/scanning-api/3-0/ , https://developer.cisco.com/meraki/scanning-api/overview/
- Scanning API receiver with Firebase (reference implementation) — https://developer.cisco.com/meraki/build/scanning-api-receiver-with-firebase-db/
- Location Services solution guide — https://developer.cisco.com/meraki/guides/location-services-solution-guide/
