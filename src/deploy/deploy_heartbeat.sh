#!/usr/bin/env bash
# Deploy only osl-heartbeat (public GET for PRTG). Touches no other function.
# SITES and BQ_TABLE are read from the live osl-process-observations function.
# Usage (Cloud Shell): PROJECT=your-gcp-project-id bash deploy/deploy_heartbeat.sh
set -euo pipefail
PROJECT="${PROJECT:?set PROJECT=your-gcp-project-id}"
REGION="${REGION:-us-central1}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"

live() { gcloud functions describe osl-process-observations --gen2 --project="$PROJECT" --region="$REGION" \
           --format="value(serviceConfig.environmentVariables.$1)"; }
SITES="$(live SITES)"; BQ_TABLE="$(live BQ_TABLE)"
[ -n "$SITES" ] && [ -n "$BQ_TABLE" ] || { echo "error: SITES or BQ_TABLE not found on osl-process-observations" >&2; exit 1; }

gcloud functions deploy osl-heartbeat --gen2 --project="$PROJECT" --region="$REGION" --runtime=python312 \
  --source="$HERE/functions" --entry-point=heartbeat --trigger-http --allow-unauthenticated \
  --service-account="osl-functions@${PROJECT}.iam.gserviceaccount.com" --memory=256Mi --max-instances=1 \
  --set-env-vars="^|^GCP_PROJECT=$PROJECT|BQ_TABLE=$BQ_TABLE|SITES=$SITES"

URL="$(gcloud functions describe osl-heartbeat --gen2 --project="$PROJECT" --region="$REGION" --format='value(serviceConfig.uri)')"
echo "Heartbeat: $URL"
curl -sS "$URL"; echo
