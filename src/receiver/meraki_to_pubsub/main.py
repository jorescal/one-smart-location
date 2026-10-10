"""meraki_to_pubsub — hardened version (2026-10-01).

Changes vs the original serverless-cmx sample:
  1. The Meraki `secret` is removed BEFORE publishing, so it never reaches
     Pub/Sub, Firestore or any other subscriber.
  2. The full POST body is no longer logged (it held the secret plus every
     client MAC/IP). Only counts are logged.
  3. No hard-coded fallback secret/validator: missing config = fail closed.
  4. Constant-time comparison, and zero-downtime rotation: MERAKI_SECRET
     (current) and MERAKI_SECRET_NEXT (new, from Secret Manager) are both accepted.
"""
import hmac
import json
import logging
import os

from google.cloud import pubsub_v1

PROJECT_ID = os.environ.get("GCP_PROJECT") or os.environ.get("GOOGLE_CLOUD_PROJECT")
VALIDATOR = os.environ.get("MERAKI_VALIDATOR", "")
SECRETS = [s for s in (os.environ.get("MERAKI_SECRET", ""), os.environ.get("MERAKI_SECRET_NEXT", "")) if s]
TOPIC_ID = os.environ.get("TOPIC_ID", "scanning-api-post")

CUSTOM_ATTRIBUTES = {"origin": "serverless-cmx", "username": "FredBloggs"}  # kept for compatibility

publisher = pubsub_v1.PublisherClient()
topic_path = publisher.topic_path(PROJECT_ID, TOPIC_ID)


def _secret_ok(value) -> bool:
    if not isinstance(value, str) or not SECRETS:
        return False
    return any(hmac.compare_digest(value.encode(), s.encode()) for s in SECRETS)


def meraki_to_pubsub(request):
    if request.method == "GET":
        if not VALIDATOR:
            logging.error("MERAKI_VALIDATOR not configured")
            return {"error": "not configured"}, 500
        return VALIDATOR, 200

    if request.method == "POST":
        body = request.get_json(force=True, silent=True)
        if not isinstance(body, dict):
            return {"error": "Invalid JSON"}, 400

        if not _secret_ok(body.pop("secret", None)):
            logging.warning("Rejected POST: wrong or missing secret")
            return {"error": "Wrong secret"}, 401

        data = body.get("data") or {}
        logging.info("Meraki POST ok: version=%s type=%s ap=%s observations=%d",
                     body.get("version"), body.get("type"), data.get("apMac"),
                     len(data.get("observations") or []))
        try:
            future = publisher.publish(topic_path, json.dumps(body).encode("utf-8"), **CUSTOM_ATTRIBUTES)
            future.result(timeout=30)
            return "", 200
        except Exception as e:  # Meraki retries on non-2xx
            logging.error("Error publishing to Pub/Sub: %s", e)
            return {"error": "publish failed"}, 500

    return {"error": "Invalid method"}, 405
