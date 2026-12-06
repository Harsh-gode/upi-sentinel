#!/usr/bin/env bash
# Deploy UPI Sentinel to Azure Container Apps.
#
#   az login
#   ./deploy/azure/deploy.sh                  # API + dashboard
#   WITH_POSTGRES=1 ./deploy/azure/deploy.sh  # + Azure Database for PostgreSQL (pgvector enabled)
#   GROQ_API_KEY=gsk_... ./deploy/azure/deploy.sh   # enable the LLM copilot
#
# Images are built in the cloud with `az acr build`, so Docker is not needed on your machine
# (this also avoids ARM-vs-x86 issues on Apple Silicon Macs).
# Delete everything afterwards with:  az group delete -n "$RG" --yes --no-wait
set -eo pipefail   # (no -u: macOS ships bash 3.2, which treats empty arrays as unset)

RG=${RG:-upi-sentinel-rg}
LOCATION=${LOCATION:-centralindia}
ENV_NAME=${ENV_NAME:-upi-sentinel-env}
API_APP=${API_APP:-upi-sentinel-api}
WEB_APP=${WEB_APP:-upi-sentinel-web}
TAG=${TAG:-$(git rev-parse --short HEAD 2>/dev/null || date +%s)}
# registry names must be globally unique, lowercase letters/numbers only
ACR=${ACR:-upisentinel$(az account show --query id -o tsv | tr -d '-' | cut -c1-8)}

cd "$(dirname "$0")/../.."
echo "==> Resource group $RG in $LOCATION"
az group create -n "$RG" -l "$LOCATION" -o none
az extension add --name containerapp --upgrade -y -o none
az provider register -n Microsoft.App --wait -o none
az provider register -n Microsoft.OperationalInsights --wait -o none

echo "==> Container registry $ACR"
az acr create -g "$RG" -n "$ACR" --sku Basic --admin-enabled true -o none
ACR_SERVER=$(az acr show -n "$ACR" --query loginServer -o tsv)
ACR_USER=$(az acr credential show -n "$ACR" --query username -o tsv)
ACR_PASS=$(az acr credential show -n "$ACR" --query "passwords[0].value" -o tsv)

echo "==> Building API image in the cloud (generates data + trains the model inside)"
az acr build -r "$ACR" -t "upi-sentinel-api:$TAG" . -o none

echo "==> Container Apps environment"
az containerapp env create -g "$RG" -n "$ENV_NAME" -l "$LOCATION" -o none

SECRETS=()
ENVVARS=("SENTINEL_CORS_ORIGINS=*")
if [[ -n "${GROQ_API_KEY:-}" ]]; then
  SECRETS+=("groq-key=$GROQ_API_KEY"); ENVVARS+=("GROQ_API_KEY=secretref:groq-key")
fi

if [[ "${WITH_POSTGRES:-0}" == "1" ]]; then
  PG=${PG:-upisentinel-pg-$(az account show --query id -o tsv | cut -c1-6)}
  PG_PASS=${PG_PASS:-$(openssl rand -base64 24 | tr -dc 'A-Za-z0-9' | head -c 20)Aa1}
  echo "==> PostgreSQL flexible server $PG (Burstable B1ms)"
  az postgres flexible-server create -g "$RG" -n "$PG" -l "$LOCATION" --tier Burstable --sku-name Standard_B1ms \
    --storage-size 32 --version 16 --admin-user sentinel --admin-password "$PG_PASS" \
    --public-access 0.0.0.0 -o none   # 0.0.0.0 = allow Azure services only
  az postgres flexible-server parameter set -g "$RG" -s "$PG" --name azure.extensions --value VECTOR -o none
  az postgres flexible-server db create -g "$RG" -s "$PG" -d sentinel -o none
  DB_URL="postgresql+psycopg://sentinel:${PG_PASS}@${PG}.postgres.database.azure.com:5432/sentinel?sslmode=require"
  SECRETS+=("database-url=$DB_URL"); ENVVARS+=("DATABASE_URL=secretref:database-url")
  echo "    (to load history into it: DATABASE_URL='$DB_URL' python -m sentinel.db init --load)"
fi

SECRET_ARGS=()
if [[ ${#SECRETS[@]} -gt 0 ]]; then SECRET_ARGS=(--secrets "${SECRETS[@]}"); fi

echo "==> API container app"
az containerapp create -g "$RG" -n "$API_APP" --environment "$ENV_NAME" \
  --image "$ACR_SERVER/upi-sentinel-api:$TAG" --registry-server "$ACR_SERVER" \
  --registry-username "$ACR_USER" --registry-password "$ACR_PASS" \
  --target-port 8000 --ingress external --cpu 1.0 --memory 2.0Gi --min-replicas 1 --max-replicas 1 \
  "${SECRET_ARGS[@]}" --env-vars "${ENVVARS[@]}" -o none
API_FQDN=$(az containerapp show -g "$RG" -n "$API_APP" --query properties.configuration.ingress.fqdn -o tsv)

echo "==> Building dashboard image (API URL baked in: https://$API_FQDN)"
az acr build -r "$ACR" -t "upi-sentinel-web:$TAG" --build-arg "NEXT_PUBLIC_API_URL=https://$API_FQDN" dashboard -o none

echo "==> Dashboard container app"
az containerapp create -g "$RG" -n "$WEB_APP" --environment "$ENV_NAME" \
  --image "$ACR_SERVER/upi-sentinel-web:$TAG" --registry-server "$ACR_SERVER" \
  --registry-username "$ACR_USER" --registry-password "$ACR_PASS" \
  --target-port 3000 --ingress external --cpu 0.5 --memory 1.0Gi --min-replicas 0 --max-replicas 2 -o none
WEB_FQDN=$(az containerapp show -g "$RG" -n "$WEB_APP" --query properties.configuration.ingress.fqdn -o tsv)

echo "==> Restricting API CORS to the dashboard"
az containerapp update -g "$RG" -n "$API_APP" --set-env-vars "SENTINEL_CORS_ORIGINS=https://$WEB_FQDN" -o none

cat <<DONE

Deployed.
  Dashboard: https://$WEB_FQDN
  API docs:  https://$API_FQDN/docs
The API needs ~1 minute after start-up to load history before it answers.
Remove everything when finished:  az group delete -n $RG --yes --no-wait
DONE
