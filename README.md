# One Smart Location and Scanning

Meraki Scanning API data on Google Cloud: presence alerts for watchlisted devices,
plus Meraki-style location analytics (visitors, passersby, capture rate, dwell,
hourly, loyalty) in BigQuery and Looker Studio. It runs fully serverless and inside
the GCP free tiers.

> This folder is a **section of the ONC HQ Lab hub** (`sections/location-scanning/`)
> and is also published as its own repository through `git subtree`. Identifying
> values (MACs, GCP project IDs, emails, endpoints) are replaced with `{{TOKENS}}`.
> Any sample data must be fabricated. Real bystander MACs or locations are never published.

## Status

Phase 1 has been live and verified since 2026-10-08 for two sites (ONC HQ and Quinta JoTe).
See [`docs/project-status.md`](docs/project-status.md), which is the source of truth.

## Layout

| Path | What it is |
|---|---|
| `docs/project-status.md` | Current status, architecture, retention, verification log, open items |
| `docs/phase1-presence-alerts-analytics.md` | How phase 1 works (functions, schemas, commands) |
| `docs/looker-studio-layout.md` | Looker Studio report guide (one page per site) |
| `docs/gcp-findings-2026-10-01.md` | Audit findings and hardening (secret rotation, leak fixes) |
| `docs/meraki-api-task-resolution.md` | Meraki Dashboard API notes |
| `docs/homelab-handoff.md` | What the ONC HQ Lab hub knew at the split (2026-09-09) |
| `docs/cross-project-update.md` | Facts this section published back to the hub (2026-10-08) |
| `tools/meraki_location_audit.py` | Read-only Meraki location/scanning audit |
| `src/` | Deployed code (`onesmart-location/`), still to be imported, see `src/README.md` |
| `claude/` | Instructions for the Claude Project tied to this section |
| `CHANGELOG.md` | Every change to this section |

## Interface with the hub

The same physical Meraki APs at the lab sites feed this pipeline. The hub documents
those devices and the network side in `docs/integrations/location-scanning.md`.
Everything about the cloud pipeline lives here.
