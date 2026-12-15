#!/usr/bin/env bash
# Deploy or redeploy only osl-anomaly (item 13b) with the same settings as osl-heartbeat.
# Run in Cloud Shell:  bash <(curl -s https://raw.githubusercontent.com/jorescal/one-smart-location/main/src/deploy/deploy_anomaly.sh)
# Creates secret osl-anomaly-key if missing. Never prints the key; prints test results and the URL.
set -euo pipefail
R="${REGION:-us-central1}"
WORK="$HOME/osl-deploy"
rm -rf "$WORK" && git clone -q --depth 1 https://github.com/jorescal/one-smart-location "$WORK"
gcloud functions describe osl-heartbeat --gen2 --region="$R" --format=json > /tmp/osl-hb.json
python3 - <<'P'
import json
d = json.load(open('/tmp/osl-hb.json'))['serviceConfig']
env = {k: v for k, v in d.get('environmentVariables', {}).items() if k != 'LOG_EXECUTION_ID'}
json.dump(env, open('/tmp/osl-env.yaml', 'w'))
open('/tmp/osl-sa.txt', 'w').write(d['serviceAccountEmail'])
print('env from osl-heartbeat:', sorted(env))
P
gcloud secrets describe osl-anomaly-key >/dev/null 2>&1 || \
  (openssl rand -hex 24 | tr -d '\n' | gcloud secrets create osl-anomaly-key --data-file=- --replication-policy=automatic)
gcloud functions deploy osl-anomaly --gen2 --runtime=python312 --region="$R" --source="$WORK/src/functions" \
  --service-account="$(cat /tmp/osl-sa.txt)" --memory=256Mi --env-vars-file=/tmp/osl-env.yaml \
  --entry-point=anomaly --trigger-http --allow-unauthenticated --max-instances=1 \
  --set-secrets=ANOMALY_KEY=osl-anomaly-key:latest --quiet 2>&1 | grep -E "^(state|updateTime):|ERROR" || true
URL=$(gcloud functions describe osl-anomaly --gen2 --region="$R" --format='value(serviceConfig.uri)')
KEY=$(gcloud secrets versions access latest --secret=osl-anomaly-key)
echo "TEST no key -> HTTP $(curl -s -o /dev/null -w '%{http_code}' "$URL")"
echo "TEST json   -> $(curl -s -H "X-OSL-Key: $KEY" "$URL")"
echo "URL: $URL"
echo "OSL-ANOMALY-DONE"
