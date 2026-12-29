> Compiled from the ONC HQ Lab project, 2026-09-09 — everything documented, discussed, or flagged on the homelab side relevant to the "Location and Scanning" project. Unlike the radiation-sensor handoff, nothing here was built by me — the Meraki Scanning API config, GCP pipeline, and Firestore store already exist on your end. This doc reflects what you showed me (screenshots) plus the risk assessment already given, not a fresh technical read of the pipeline. Flag anything I've gotten wrong or incomplete — I don't have direct access to the GCP project or the Meraki Scanning API config myself.

# Location and Scanning — Homelab-Side Handoff

## 1. Why this document exists

"Location and Scanning" started as something you showed me inside the ONC HQ Lab project — screenshots of a Meraki Scanning API config, a GCP Firestore document, a GCP Pub/Sub console, and Meraki's own "Location analytics" dashboard. Once it became clear the goal is a fully cloud-hosted, externally-facing product (your own version of Meraki's Location analytics, for external users, not a homelab-monitoring feature), it was split out into its own Claude project on 2026-09-08 — same reasoning as the dosimeter split. ONC HQ Lab's docs now keep only the interface fact that the same physical APs feed it (see §4); everything about the GCP pipeline itself belongs in that separate project.

## 2. What's already built, per what you showed me (not independently verified by me)

- **Meraki side:** Network-wide → General → Location and Scanning is configured on the same org as ONC HQ Lab (AP 1, AP 2) — a **Validator token** and a webhook **POST URL** are set, pushing client observations (MAC, RSSI, GPS-derived location) out of the Meraki dashboard.
- **GCP side:** a **Pub/Sub** subscription is receiving those webhook posts, and a downstream process (Cloud Function or similar — you referenced n8n at one point too, not yet confirmed which is the actual mechanism) writes observations into **Firestore**, into what appeared to be a `MerakiObservation`-shaped document: fields for client MAC, IP, and precise GPS coordinates were visible in the console screenshot you shared.
- **Dashboard:** Meraki's own native "Location analytics" view, for the network "Site A" (its name since the networks were combined on 2026-12-07), is already live and showing data — this is the feature you want to reproduce independently, for external users, rather than relying on Meraki's own dashboard.
- **Product framing (your words):** "100% cloud... similar way as the Location analytics from the Meraki dashboard but for external users."

I have not seen the actual Cloud Function/n8n source, the exact Pub/Sub topic/subscription names, or the full Firestore schema beyond what appeared in the one document screenshot — that's the material still needed before any repo or fuller documentation can be built (see §5).

## 3. Risk assessment already given (summary — full detail was in an earlier chat turn)

When you asked whether any of this was safe to publish, the assessment broke into distinct risk categories, each needing a different fix — not one blanket "redact everything":

- **Your own network's identifying values** (same class as `onc-hq-lab`'s IPs/MACs/keys) — solvable with the same RFC 5737/3849/2606 placeholder + `[REDACTED-*]` methodology already proven on that repo.
- **The pasted Meraki Scanning API Validator token** — a live credential, not just an identifying value. **Compromised, needs rotation** (Meraki dashboard → Network-wide → General → Location and Scanning → Validator) — this is flagged in `ip-vlan-plan.md` as an open item and, as of this writing, rotation hasn't been confirmed back to me.
- **Precise GPS coordinates** — a genuinely different risk class from an IP or MAC: there's no safe partial redaction for a real location. If this project ever needs example data (docs, demos, a portfolio repo), it needs **synthetic/fabricated coordinates**, never a redacted version of a real one.
- **Live, callable cloud endpoints** — the Pub/Sub topic, any webhook/Cloud Function URL, GCP project IDs. These should be described in any documentation, never shown as literal live values, and sourced from environment config/secrets rather than hardcoded.
- **Real third-party bystander data** — the captured visitor MAC/RSSI/GPS in that Firestore document belongs to someone who never consented to being in a portfolio or demo. This is a data-ethics issue distinct from your own opsec: any published example must use fabricated sample data, never a real captured observation, however redacted.

## 4. What's documented in ONC HQ Lab (interface fact only)

Added 2026-09-09 to `ip-vlan-plan.md`, under Wireless → new subsection "Location and Scanning API — interface fact only (separate project)":

> Meraki → Network-wide → General → Location and Scanning (same Building 1/Building 2 APs, same org) is a distinct Meraki feature from the IoT Radio Settings MQTT streaming — it's the dashboard's native Scanning API, configured with a Validator token and a webhook POST URL, feeding client MAC/RSSI/GPS-derived-location observations to an external, fully cloud-hosted pipeline (GCP Pub/Sub → Firestore). That pipeline's purpose has diverged into its own externally-facing product idea... and has been split into its own project, "Location and Scanning"... This doc keeps only the interface fact that the same physical APs feed it; everything else lives in that separate project, not here.

Nothing else about this project exists anywhere in ONC HQ Lab's 8 docs — `homelab_build_plan_v5.md` and the others have zero mentions of GCP, Pub/Sub, Firestore, or n8n. This is a clean split, not a partial one.

## 5. What I still need from you to do anything further with this project

- The actual Cloud Function (or n8n workflow) source that sits between Pub/Sub and Firestore — I've only seen its output, not its logic.
- The real Pub/Sub topic/subscription name and the Firestore collection/document schema in full (the one document screenshot only showed a partial field list).
- Confirmation of whether the ingestion mechanism is a GCP Cloud Function, n8n, or something else — you mentioned n8n once but it wasn't confirmed as the actual mechanism in use.
- Whatever you envision for the "for external users" product surface — is this a dashboard, an API other people's apps would call, something else? Nothing about the intended product shape has been scoped yet beyond "modeled on Meraki's Location analytics."
- Confirmation the Validator token has been rotated (still outstanding as of this writing).

## 6. If/when you build a public GitHub repo for this project

Per your own priority order, this is third — after IoT sensors and the radiation sensor — and explicitly blocked on the two items above (real source + synthetic sample data). When it's time: same redaction methodology as `onc-hq-lab` for anything identifying your own infrastructure, plus the harder constraint unique to this project — every example, screenshot, or sample payload in the published version must use **fabricated data end-to-end** (fake MACs, fake GPS coordinates, fake visitor counts), never a redacted version of anything real, because the underlying data describes real bystanders, not just your own network.

## 7. Cross-reference

- `ip-vlan-plan.md` — Wireless → "Location and Scanning API — interface fact only" subsection (added 2026-09-09), Change Log entry same date.
- Everything else about this project — GCP pipeline detail, product design, sample schemas — lives only in this chat's history right now, not in any project doc. Worth giving it its own Claude project (same as the radiation sensor) once you're ready to build it out, rather than letting it stay ONC HQ Lab chat history indefinitely.
