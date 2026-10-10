# src/: deployed code (pending import)

The deployed code (`onesmart-location/`: receiver, Cloud Functions, deploy script,
tests, `tools/device_profile.py`) was not part of the Claude Project export of
2026-10-10. The status doc places it in the "Location and scanning" folder and in the
bundle `onesmart-location-deploy.tgz`.

To import it, copy that folder here, then run `tools/sanitize.py apply` and
`tools/sync.sh check location-scanning` from the hub before committing.
