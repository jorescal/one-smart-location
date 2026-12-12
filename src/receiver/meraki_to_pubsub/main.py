"""meraki_to_pubsub — hardened version (2026-10-01).

Changes vs the original serverless-cmx sample:
  1. The Meraki `secret` is removed BEFORE publishing, so it never reaches
     Pub/Sub, Firestore or any other subscriber.
  2. The full POST body is no longer logged (it held the secret plus every
     client MAC/IP). Only counts are logged.
  3. No hard-coded fallback secret/validator: missing config = fail closed.
  4. Constant-time comparison, and zero-downtime rotation: MERAKI_SECRET
     (current) and MERAKI_SECRET_NEXT (new, from Secret Manager) are both accepted.

2026-12-11 (hub L3, slow responses): one structured timing line per POST, printed
to stdout so Cloud Logging stores it as jsonPayload (the root logger is at WARNING,
so logging.info lines were never emitted). It holds durations and counts only: no
MACs, IPs or secret. severity is WARNING when the whole request took >= 800 ms.
Find them with: jsonPayload.message="meraki_post timing"
"""
import hmac
import json
import logging
import os
import time

from google.cloud import pubsub_v1

PROJECT_ID = os.environ.get("GCP_PROJECT") or os.environ.get("GOOGLE_CLOUD_PROJECT")
VALIDATOR = os.environ.get("MERAKI_VALIDATOR", "")
SECRETS = [s for s in (os.environ.get("MERAKI_SECRET", ""), os.environ.get("MERAKI_SECRET_NEXT", "")) if s]
TOPIC_ID = os.environ.get("TOPIC_ID", "scanning-api-post")

CUSTOM_ATTRIBUTES = {"origin": "serverless-cmx", "username": "FredBloggs"}  # kept for compatibility

publisher = pubsub_v1.PublisherClient()
_STARTED = time.time()
_count = {"posts": 0}
topic_path = publisher.topic_path(PROJECT_ID, TOPIC_ID)


def _secret_ok(value) -> bool:
    if not isinstance(value, str) or not SECRETS:
        return False
    return any(hmac.compare_digest(value.encode(), s.encode()) for s in SECRETS)


def _timing(t0, marks, **fields):
    """Print one JSON line with the elapsed ms of each step (marks: [(name, perf_counter)])."""
    out, prev = {}, t0
    for name, t in marks:
        out[name + "_ms"] = round((t - prev) * 1000, 1)
        prev = t
    total = round((prev - t0) * 1000, 1)
    print(json.dumps({
        "severity": "WARNING" if total >= 800 else "INFO",
        "message": "meraki_post timing",
        "total_ms": total, **out, **fields,
        "instance_posts": _count["posts"],
        "instance_age_s": int(time.time() - _STARTED),
    }), flush=True)


def meraki_to_pubsub(request):
    if request.method == "GET":
        if not VALIDATOR:
            logging.error("MERAKI_VALIDATOR not configured")
            return {"error": "not configured"}, 500
        return VALIDATOR, 200

    if request.method == "POST":
        t0 = time.perf_counter()
        _count["posts"] += 1
        body = request.get_json(force=True, silent=True)
        t_parse = time.perf_counter()
        if not isinstance(body, dict):
            return {"error": "Invalid JSON"}, 400

        if not _secret_ok(body.pop("secret", None)):
            logging.warning("Rejected POST: wrong or missing secret")
            return {"error": "Wrong secret"}, 401
        t_validate = time.perf_counter()

        data = body.get("data") or {}
        fields = {"version": body.get("version"), "type": body.get("type"),
                  "observations": len(data.get("observations") or []),
                  "body_bytes": request.content_length}
        try:
            payload = json.dumps(body).encode("utf-8")
            t_encode = time.perf_counter()
            future = publisher.publish(topic_path, payload, **CUSTOM_ATTRIBUTES)
            t_submit = time.perf_counter()
            future.result(timeout=30)
            t_publish = time.perf_counter()
            _timing(t0, [("parse", t_parse), ("validate", t_validate), ("encode", t_encode),
                         ("publish_submit", t_submit), ("publish_wait", t_publish)], **fields)
            return "", 200
        except Exception as e:  # Meraki retries on non-2xx
            logging.error("Error publishing to Pub/Sub: %s", e)
            _timing(t0, [("parse", t_parse), ("validate", t_validate), ("failed", time.perf_counter())],
                    error=type(e).__name__, **fields)
            return {"error": "publish failed"}, 500

    return {"error": "Invalid method"}, 405
