# Changelog: location-scanning

Format: `YYYY-MM-DD [origin] summary`. Origin is `hub` (edited inside ONC HQ Lab),
`section` (edited in this repo or its Claude Project) or `import`.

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
