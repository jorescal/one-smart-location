#!/usr/bin/env bash
# One Smart Location — READ-ONLY discovery of the existing GCP pipeline.
# Answers: which Pub/Sub topic gets Meraki posts, what one message looks like,
# whether Firestore stores the Meraki `secret`, and which URLs exist (receiver / n8n).
#
# Run in Google Cloud Shell (already logged in):   PROJECT=my-project bash gcp_discovery.sh
# or on your Mac after:  gcloud auth login && gcloud auth application-default login
#
# The only thing it creates is a temporary Pub/Sub subscription "osl-discovery-tmp"
# (to copy ONE message without touching your real subscribers), deleted at the end.
# Output: gcp_discovery_report.txt. MACs, IPs, coordinates, user IDs and the secret
# are REPLACED with fake values (your own AP MACs are kept) before anything is written, so the report is safe to share.
set -u

PROJECT="${PROJECT:-$(gcloud config get-value project 2>/dev/null)}"
[ -z "$PROJECT" ] && { echo "Set PROJECT=your-project-id"; exit 1; }
TOPIC="${TOPIC:-}"
WAIT_SECONDS="${WAIT_SECONDS:-180}"
OUT="gcp_discovery_report.txt"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
gcloud config set project "$PROJECT" >/dev/null 2>&1

section () { printf '\n==================== %s ====================\n' "$1" | tee -a "$OUT"; }
run () { echo "\$ $*" >>"$OUT"; "$@" >>"$OUT" 2>&1 || echo "(command failed or no permission)" >>"$OUT"; }

: >"$OUT"
echo "One Smart Location discovery — project $PROJECT — $(date -u +%FT%TZ)" | tee -a "$OUT"

section "1. Account and enabled APIs"
run gcloud auth list --format="value(account,status)"
gcloud services list --enabled --format="value(config.name)" 2>&1 | grep -E "pubsub|firestore|cloudfunctions|run|bigquery|eventarc"

section "2. Pub/Sub topics and subscriptions"
run gcloud pubsub topics list --format="table(name.basename())"
run gcloud pubsub subscriptions list --format="table(name.basename(),topic.basename(),pushConfig.pushEndpoint,ackDeadlineSeconds)"

section "3. Receivers: Cloud Functions + Cloud Run (look for the Meraki POST URL and n8n)"
run gcloud functions list --format="table(name.basename(),environment,state,url)"
run gcloud run services list --format="table(metadata.name,status.url)"
run gcloud compute instances list --format="table(name,zone.basename(),status,networkInterfaces[0].accessConfigs[0].natIP)"

section "4. One sample Pub/Sub message (redacted)"
if [ -z "$TOPIC" ]; then
  mapfile -t TOPICS < <(gcloud pubsub topics list --format="value(name.basename())" 2>/dev/null)
  if [ "${#TOPICS[@]}" -eq 1 ]; then TOPIC="${TOPICS[0]}"; fi
fi
if [ -z "$TOPIC" ]; then
  echo "More than one topic (or none). Re-run with TOPIC=<name> to capture a sample." | tee -a "$OUT"
else
  echo "Topic: $TOPIC — waiting up to ${WAIT_SECONDS}s for Meraki's next post…" | tee -a "$OUT"
  gcloud pubsub subscriptions create osl-discovery-tmp --topic="$TOPIC" \
    --ack-deadline=30 --message-retention-duration=10m --expiration-period=1d >/dev/null 2>&1
  end=$((SECONDS + WAIT_SECONDS))
  while [ $SECONDS -lt $end ]; do
    gcloud pubsub subscriptions pull osl-discovery-tmp --auto-ack --limit=1 --format=json >"$TMP/msg.json" 2>/dev/null
    [ -s "$TMP/msg.json" ] && [ "$(cat "$TMP/msg.json")" != "[]" ] && break
    sleep 10
  done
  gcloud pubsub subscriptions delete osl-discovery-tmp --quiet >/dev/null 2>&1
fi

section "5. Firestore collections and field names (values not shown)"
TOKEN="$(gcloud auth print-access-token 2>/dev/null)"
FS="https://firestore.googleapis.com/v1/projects/$PROJECT/databases/(default)/documents"
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"pageSize":50}' "$FS:listCollectionIds" >"$TMP/cols.json"
python3 - "$TMP/cols.json" >"$TMP/cols.txt" <<'PY'
import json,sys
print("\n".join(json.load(open(sys.argv[1])).get("collectionIds",[])))
PY
: >"$TMP/docs.jsonl"
while read -r col; do
  [ -z "$col" ] && continue
  curl -s -H "Authorization: Bearer $TOKEN" "$FS/$col?pageSize=3" \
    | python3 -c "import json,sys; d=json.load(sys.stdin); print(json.dumps({'collection':'$col','docs':d.get('documents',[])}))" >>"$TMP/docs.jsonl"
done <"$TMP/cols.txt"

section "6. Function source: does the writer handle 'secret'?"
: >"$TMP/src_hits.txt"
for fn in $(gcloud functions list --format="value(name)" 2>/dev/null); do
  gcloud functions describe "$fn" --format=json >"$TMP/fn.json" 2>/dev/null || continue
  SRC=$(python3 -c "
import json; d=json.load(open('$TMP/fn.json'))
s=(d.get('buildConfig',{}).get('source',{}) or {}).get('storageSource') or {}
print(f\"gs://{s['bucket']}/{s['object']}\" if s else d.get('sourceArchiveUrl',''))")
  [ -z "$SRC" ] && continue
  mkdir -p "$TMP/src"; rm -rf "$TMP/src/"*
  gcloud storage cp "$SRC" "$TMP/src/s.zip" >/dev/null 2>&1 && (cd "$TMP/src" && unzip -qo s.zip 2>/dev/null)
  echo "--- ${fn##*/} ($SRC)" >>"$TMP/src_hits.txt"
  grep -rnE -i "secret|firestore|collection\(|\.set\(|\.add\(|validator" "$TMP/src" \
    --include=*.js --include=*.ts --include=*.py --include=*.go 2>/dev/null \
    | sed "s#$TMP/src/##" | sed -E 's/(["'\''])[A-Za-z0-9_\-]{12,}(["'\''])/\1[REDACTED]\2/g' | head -40 >>"$TMP/src_hits.txt"
done
cat "$TMP/src_hits.txt" >>"$OUT"

section "7. Redacted sample + Firestore analysis"
python3 - "$TMP/msg.json" "$TMP/docs.jsonl" >>"$OUT" <<'PY'
import base64, json, re, sys
MAC = re.compile(r"\b([0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}\b")
IP4 = re.compile(r"\b(\d{1,3}\.){3}\d{1,3}\b")
macs = {}
APS = set()
def fake_mac(m):
    k = m.group(0).lower().replace("-", ":")
    macs.setdefault(k, "00:00:5e:00:53:%02x" % (len(macs) + 1))
    return macs[k]
def scrub(o, secret=None):
    if isinstance(o, dict):
        out = {}
        for k, v in o.items():
            kl = k.lower()
            if kl in ("secret", "sharedsecret", "validator") and isinstance(v, str):
                out[k] = f"[REDACTED secret, {len(v)} chars]"
            elif kl in ("lat", "lng", "latitude", "longitude") and isinstance(v, (int, float)):
                out[k] = 0.0
            elif kl in ("apmac", "nearestapmac") and isinstance(v, str):
                out[k] = v.lower()   # your own AP -> kept, needed to pick the site
                APS.add(v.lower())
            elif kl in ("userid", "email", "user") and isinstance(v, str):
                out[k] = "[REDACTED]"
            else:
                out[k] = scrub(v, secret)
        return out
    if isinstance(o, list):
        return [scrub(x, secret) for x in o[:3]] + ([f"... {len(o)-3} more"] if len(o) > 3 else [])
    if isinstance(o, str):
        if secret and o == secret:
            return "[REDACTED secret]"
        return IP4.sub("192.0.2.1", MAC.sub(fake_mac, o))
    return o

secret = None
try:
    msgs = json.load(open(sys.argv[1]))
except Exception:
    msgs = []
if not msgs:
    print("No message captured (Meraki posts every 1-3 min; re-run with a longer WAIT_SECONDS, or TOPIC=<name>).")
else:
    m = msgs[0]["message"]
    raw = base64.b64decode(m.get("data", "")).decode("utf-8", "replace")
    print("Attributes:", json.dumps(scrub(m.get("attributes", {}))))
    try:
        body = json.loads(raw)
        secret = body.get("secret") if isinstance(body, dict) else None
        shape = "full Meraki body {version,secret,type,data}" if isinstance(body, dict) and "data" in body \
            else "bare list" if isinstance(body, list) else f"dict with keys {list(body)[:10]}"
        print("Shape:", shape)
        if isinstance(body, dict):
            print("version:", body.get("version"), "| type:", body.get("type"),
                  "| secret present in message:", "secret" in body)
            obs = (body.get("data") or {}).get("observations") or []
            print("observations in this message:", len(obs))
        red = json.dumps(scrub(body, secret), indent=2)
        print("AP MACs seen in this message (your APs, not redacted):", ", ".join(sorted(APS)) or "none")
        print(red[:6000])
    except json.JSONDecodeError:
        print("Message is not JSON. First 300 chars (redacted):", scrub(raw[:300]))

print("\n--- Firestore")
hits = []
def walk(fields, path):
    for k, v in (fields or {}).items():
        t = next(iter(v)) if isinstance(v, dict) and v else "?"
        p = f"{path}.{k}"
        yield p, t
        if k.lower() in ("secret", "sharedsecret"):
            hits.append(p + " (field named secret)")
        if t == "stringValue" and secret and v[t] == secret:
            hits.append(p + " (value EQUALS the Meraki secret)")
        if t == "mapValue":
            yield from walk(v[t].get("fields"), p)
        if t == "arrayValue":
            for i, e in enumerate((v[t].get("values") or [])[:2]):
                if "mapValue" in e:
                    yield from walk(e["mapValue"].get("fields"), f"{p}[{i}]")
try:
    lines = open(sys.argv[2]).read().splitlines()
except Exception:
    lines = []
if not lines:
    print("No collections found (or no permission / Firestore in Datastore mode / named database).")
for line in lines:
    c = json.loads(line)
    print(f"\ncollection '{c['collection']}': {len(c['docs'])} sample doc(s)")
    seen = {}
    for d in c["docs"]:
        for p, t in walk(d.get("fields"), ""):
            seen[p] = t
    for p, t in sorted(seen.items()):
        print(f"   {p.lstrip('.')}: {t.replace('Value','')}")
print("\nSECRET CHECK:", "STORED -> " + "; ".join(sorted(set(hits))) if hits
      else "no 'secret' field and no value equal to the Meraki secret in the sampled docs")
PY

echo
echo "Report written to $OUT — review it, then upload it to Claude (or copy it into the 'Location and scanning' folder)."
