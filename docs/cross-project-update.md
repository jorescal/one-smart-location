# Cross-project update: "One Smart Location and scanning" (2026-10-08)

> Paste this into, or upload it to, any other Claude project that references this one (for example ONC HQ Lab), so its docs can record the current status. Full detail lives in the "One Smart Location and scanning" project.

## Status in one paragraph

Phase 1 is **live and verified**. Meraki Scanning API v2 data from 5 devices feeds GCP project `{{GCP_PROJECT_ID}}`, and alerts and statistics run for two sites:

- **ONC HQ:** Rancho AP, Aparta AP and ONCHQ FW.
- **Quinta JoTe:** Quinta JoTe FW and AP Pool JoTe.

Alerts fire when a watchlisted MAC is detected, and again when it's no longer seen for 10 minutes. Each site also gets an hourly count of unknown devices. Meraki-style statistics (visitors, passersby, capture rate, dwell, hourly, loyalty) are computed in BigQuery for Looker Studio. Everything stays inside GCP free tiers: about 1.1 GB of storage per 400 days.

## Facts other projects should update

| Topic | Old understanding | Current fact |
|---|---|---|
| Ingestion mechanism | "Cloud Function or n8n, unconfirmed" | **Two Cloud Functions** (`meraki_to_pubsub` → Pub/Sub `scanning-api-post` → `pubsub_to_firestore`). No n8n. |
| Scanning API version | unknown | ONC HQ: **v2** (`DevicesSeen`, one POST per AP). Quinta JoTe: **v3** since 2026-10-09. Both go to the same receiver, and the processor handles both. |
| Validator/secret rotation (open item in ONC HQ Lab `ip-vlan-plan.md`) | Outstanding | **Done 2026-10-01.** Secret rotated to 32 characters in Secret Manager and set on all Meraki networks; old secret removed. The validator is not a credential; the shared secret is. |
| Secret exposure | Secret stored in Firestore and logs | **Fixed:** stripped before publish; no body logging |
| Firestore history | Assumed full history | Legacy writer keeps **1 document** (latest post only). History now lives in **BigQuery `location.sightings`**, from 2026-10-08. |
| Sites | Rancho / Aparta as separate sites | Rancho and Aparta APs + ONCHQ FW = **ONC HQ** site; Quinta JoTe FW + Pool AP = **Quinta JoTe** site |
| Retention | n/a | Sightings 400 days, visitor days 430 days, alert history 400 days (Firestore TTL), logs 30 days |
| Public GitHub repo | Pending | Still pending. It must use fabricated data only. |

## Suggested line for ONC HQ Lab `ip-vlan-plan.md` (Change Log)

> 2026-10-08: Location and Scanning (separate project) — the Scanning API secret was rotated on 2026-10-01 and the open item is closed. Pipeline confirmed as Cloud Functions → Pub/Sub → BigQuery/Firestore in `{{GCP_PROJECT_ID}}`. Phase 1 (presence alerts + analytics) is live for the ONC HQ (Rancho AP, Aparta AP, ONCHQ FW) and Quinta JoTe sites. The same physical APs feed it; no change to the lab network config.

## Next steps (owned by the Location project)

1. Looker Studio report, one page per site.
2. Phase 2: alerts to a phone channel (Telegram, email, WhatsApp or n8n).
3. More watchlist devices, with consent.
4. Storage re-check after one week.
