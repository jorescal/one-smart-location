#!/usr/bin/env python3
"""Remove the Meraki `secret` field from documents already stored in Firestore.

Found 2026-10-01: every MerakiObservation doc stores the full Meraki POST body,
including the top-level `secret`. Fix the writer first (stop storing it), rotate
the secret in Meraki, then run this once to clean old documents.

  pip install --user google-cloud-firestore
  python3 firestore_strip_secret.py --project {{GCP_PROJECT_ID}}            # dry run, counts only
  python3 firestore_strip_secret.py --project {{GCP_PROJECT_ID}} --apply    # actually delete the field
"""
import argparse

from google.cloud import firestore

p = argparse.ArgumentParser()
p.add_argument("--project", required=True)
p.add_argument("--collection", default="MerakiObservation")
p.add_argument("--apply", action="store_true")
a = p.parse_args()

db = firestore.Client(project=a.project)
batch, pending, total, with_secret = db.batch(), 0, 0, 0
for doc in db.collection(a.collection).select(["secret"]).stream():
    total += 1
    if "secret" in (doc.to_dict() or {}):
        with_secret += 1
        if a.apply:
            batch.update(doc.reference, {"secret": firestore.DELETE_FIELD})
            pending += 1
            if pending == 400:
                batch.commit(); batch, pending = db.batch(), 0
if a.apply and pending:
    batch.commit()
print(f"{total} docs scanned, {with_secret} had 'secret'" + (" -> removed" if a.apply else " (dry run, nothing changed)"))
