#!/usr/bin/env bash
# Reference deploy to Cloud Run. NOT run as part of this project (no GCP project here);
# read it as the checklist of what a deploy needs. Usage:
#   PROJECT=my-gcp-project REGION=us-central1 ./07-deployment/cloudrun.sh
set -euo pipefail
: "${PROJECT:?set PROJECT}" "${REGION:=us-central1}"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT}/docsqa/docsqa:$(git rev-parse --short HEAD)"

# 1. The API key lives in Secret Manager, not in the image or the service config:
#    printf %s "$ANTHROPIC_API_KEY" | gcloud secrets create anthropic-api-key --data-file=- --project "$PROJECT"

# 2. Build and push the image (Artifact Registry repo "docsqa" must exist).
gcloud builds submit --project "$PROJECT" --tag "$IMAGE" --gcs-log-dir "gs://${PROJECT}_cloudbuild/logs" \
  --config <(printf 'steps:\n- name: gcr.io/cloud-builders/docker\n  args: [build, -f, 07-deployment/Dockerfile, -t, %s, .]\nimages: [%s]\n' "$IMAGE" "$IMAGE")

# 3. Deploy. Concurrency matches DOCSQA_MAX_CONCURRENCY so one instance never queues more
#    model calls than it allows; min-instances=1 avoids cold starts for the first user.
gcloud run deploy docsqa --project "$PROJECT" --region "$REGION" --image "$IMAGE" \
  --port 8080 --cpu 1 --memory 512Mi --concurrency 8 --min-instances 1 --max-instances 10 \
  --timeout 60 --set-env-vars DOCSQA_MODEL=fast,DOCSQA_CACHE=1,DOCSQA_MAX_CONCURRENCY=8 \
  --set-secrets ANTHROPIC_API_KEY=anthropic-api-key:latest \
  --no-allow-unauthenticated
