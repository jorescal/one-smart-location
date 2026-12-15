#!/usr/bin/env bash
# One Smart Location — deploy presence alerts + analytics to GCP.
# Re-runnable: "already exists" errors on create steps are ignored.
# Requires: gcloud, bq, an authenticated account with Owner/Editor on the project.
set -uo pipefail

# ---------- EDIT THESE ----------
PROJECT="${PROJECT:?set PROJECT=your-gcp-project-id}"
REGION="${REGION:-us-central1}"
RAW_TOPIC="${RAW_TOPIC:?set RAW_TOPIC=the existing Pub/Sub topic that receives Meraki posts}"
DATASET="${DATASET:-location}"
# AP MAC -> site. Only these APs are counted. Format: "Name=mac,mac;Name=mac"
SITES="${SITES:?set SITES='ONC HQ={{MAC_AP_RANCHO}},{{MAC_AP_APARTA}},{{MAC_FW_ONCHQ}};Quinta JoTe={{MAC_FW_QUINTAJOTE}},{{MAC_AP_POOL_JOTE}}'}"
WEBHOOK_URL="${WEBHOOK_URL:-}"   # empty = use the built-in alert sink (osl-alert-sink)
EVENTS_TOPIC="presence-events"
SA_NAME="osl-functions"
# --------------------------------

SA="${SA_NAME}@${PROJECT}.iam.gserviceaccount.com"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
gcloud config set project "$PROJECT" >/dev/null

echo "== APIs"
gcloud services enable cloudfunctions.googleapis.com run.googleapis.com eventarc.googleapis.com \
  cloudbuild.googleapis.com cloudscheduler.googleapis.com pubsub.googleapis.com \
  firestore.googleapis.com bigquery.googleapis.com secretmanager.googleapis.com artifactregistry.googleapis.com

echo "== Service account + roles"
gcloud iam service-accounts create "$SA_NAME" --display-name="One Smart Location functions" 2>/dev/null
for role in roles/datastore.user roles/pubsub.publisher roles/bigquery.dataEditor roles/bigquery.jobUser \
            roles/secretmanager.secretAccessor roles/run.invoker roles/eventarc.eventReceiver; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$SA" --role="$role" --condition=None >/dev/null
done

echo "== Secrets"
if ! gcloud secrets describe osl-mac-salt >/dev/null 2>&1; then
  openssl rand -hex 32 | tr -d '\n' | gcloud secrets create osl-mac-salt --data-file=- --replication-policy=automatic
fi
if ! gcloud secrets describe osl-anomaly-key >/dev/null 2>&1; then   # key PRTG sends to osl-anomaly
  openssl rand -hex 24 | tr -d '\n' | gcloud secrets create osl-anomaly-key --data-file=- --replication-policy=automatic
fi
if ! gcloud secrets describe osl-webhook-secret >/dev/null 2>&1; then
  openssl rand -hex 32 | tr -d '\n' | gcloud secrets create osl-webhook-secret --data-file=- --replication-policy=automatic
  echo "   created osl-webhook-secret (read it with: gcloud secrets versions access latest --secret=osl-webhook-secret)"
fi

echo "== Firestore TTL: alerts/ documents deleted after their expireAt (ALERT_RETENTION_DAYS, default 400)"
gcloud firestore fields ttls update expireAt --collection-group=alerts --enable-ttl --async -q 2>/dev/null

echo "== Pub/Sub events topic"
gcloud pubsub topics create "$EVENTS_TOPIC" 2>/dev/null

echo "== Firestore index for the absence sweeper"
gcloud firestore indexes composite create --collection-group=presence \
  --field-config=field-path=state,order=ascending \
  --field-config=field-path=lastSeen,order=ascending 2>/dev/null

echo "== BigQuery"
bq --location=US mk --dataset "$PROJECT:$DATASET" 2>/dev/null
bq mk --table --time_partitioning_field=time --time_partitioning_expiration=34560000 \
  "$PROJECT:$DATASET.sightings" "$HERE/bigquery/sightings_schema.json" 2>/dev/null   # 400-day retention
bq mk --table --time_partitioning_field=local_date --time_partitioning_expiration=37152000 \
  "$PROJECT:$DATASET.visitor_days" "$HERE/bigquery/visitor_days_schema.json" 2>/dev/null   # 430 days: 400 + 30-day loyalty look-back
sed -e "s/\${PROJECT}/$PROJECT/g" -e "s/\${DATASET}/$DATASET/g" "$HERE/bigquery/views.sql" \
  | bq query --use_legacy_sql=false >/dev/null && echo "   views created"

COMMON=(--gen2 --runtime=python312 --region="$REGION" --source="$HERE/functions"
        --service-account="$SA" --memory=256Mi
        --set-env-vars="^|^GCP_PROJECT=$PROJECT|EVENTS_TOPIC=$EVENTS_TOPIC|BQ_TABLE=$PROJECT.$DATASET.sightings|ABSENCE_MINUTES=10|SITES=$SITES")

echo "== Functions"
gcloud functions deploy osl-process-observations "${COMMON[@]}" \
  --entry-point=process_observations --trigger-topic="$RAW_TOPIC" --trigger-service-account="$SA" --retry \
  --set-secrets=MAC_SALT=osl-mac-salt:latest

gcloud functions deploy osl-sweep-absences "${COMMON[@]}" \
  --entry-point=sweep_absences --trigger-http --no-allow-unauthenticated

gcloud functions deploy osl-unknown-summary "${COMMON[@]}" \
  --entry-point=unknown_summary --trigger-http --no-allow-unauthenticated

gcloud functions deploy osl-daily-rollup "${COMMON[@]}" \
  --entry-point=daily_rollup --trigger-http --no-allow-unauthenticated

# Monitoring endpoint, public GET (ages only). --max-instances=1 caps BigQuery use.
gcloud functions deploy osl-heartbeat "${COMMON[@]}" \
  --entry-point=heartbeat --trigger-http --allow-unauthenticated --max-instances=1

# Anomaly numbers for PRTG (item 13b): GET with header X-OSL-Key = secret osl-anomaly-key.
# Counts only; recomputed once per completed hour. --max-instances=1 keeps one cache.
gcloud functions deploy osl-anomaly "${COMMON[@]}" \
  --entry-point=anomaly --trigger-http --allow-unauthenticated --max-instances=1 \
  --set-secrets=ANOMALY_KEY=osl-anomaly-key:latest

if [ -z "$WEBHOOK_URL" ]; then
  gcloud functions deploy osl-alert-sink "${COMMON[@]}" \
    --entry-point=alert_sink --trigger-http --allow-unauthenticated \
    --set-secrets=WEBHOOK_SECRET=osl-webhook-secret:latest
  WEBHOOK_URL=$(gcloud functions describe osl-alert-sink --gen2 --region="$REGION" --format='value(serviceConfig.uri)')
  echo "   built-in alert sink: $WEBHOOK_URL"
fi
if gcloud secrets describe osl-webhook-url >/dev/null 2>&1; then
  printf '%s' "$WEBHOOK_URL" | gcloud secrets versions add osl-webhook-url --data-file=- >/dev/null
else
  printf '%s' "$WEBHOOK_URL" | gcloud secrets create osl-webhook-url --data-file=- --replication-policy=automatic
fi

gcloud functions deploy osl-deliver-webhook "${COMMON[@]}" \
  --entry-point=deliver_webhook --trigger-topic="$EVENTS_TOPIC" --trigger-service-account="$SA" --retry \
  --set-secrets=WEBHOOK_URL=osl-webhook-url:latest,WEBHOOK_SECRET=osl-webhook-secret:latest

echo "== Scheduler"
SWEEP_URL=$(gcloud functions describe osl-sweep-absences --gen2 --region="$REGION" --format='value(serviceConfig.uri)')
SUMMARY_URL=$(gcloud functions describe osl-unknown-summary --gen2 --region="$REGION" --format='value(serviceConfig.uri)')
ROLLUP_URL=$(gcloud functions describe osl-daily-rollup --gen2 --region="$REGION" --format='value(serviceConfig.uri)')
gcloud scheduler jobs create http osl-daily-rollup --location="$REGION" --schedule="10 * * * *" \
  --time-zone="America/Costa_Rica" --uri="$ROLLUP_URL" --http-method=POST --oidc-service-account-email="$SA" 2>/dev/null
gcloud scheduler jobs run osl-daily-rollup --location="$REGION" >/dev/null 2>&1 && echo "   first rollup triggered"
gcloud scheduler jobs create http osl-sweep --location="$REGION" --schedule="* * * * *" \
  --uri="$SWEEP_URL" --http-method=POST --oidc-service-account-email="$SA" 2>/dev/null
gcloud scheduler jobs create http osl-unknown-summary --location="$REGION" --schedule="0 * * * *" \
  --time-zone="America/Costa_Rica" --uri="$SUMMARY_URL" --http-method=POST --oidc-service-account-email="$SA" 2>/dev/null

echo
echo "Done. Next:"
echo "  pip install --user google-cloud-firestore"
echo "  PROJECT=$PROJECT python3 tools/watchlist.py add <mac> \"<label>\""
echo "  Alerts:  gcloud logging read 'jsonPayload.message:\"[ALERT]\"' --freshness=1h --format='value(timestamp,jsonPayload.message)'"
