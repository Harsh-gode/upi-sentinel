# Deploying to Azure Container Apps

The API and the dashboard run as two containers in Azure Container Apps. The images are built in Azure Container
Registry, and PostgreSQL (Azure Database for PostgreSQL with pgvector) is optional.

```
Browser ──> upi-sentinel-web (Next.js, :3000) ──HTTPS──> upi-sentinel-api (FastAPI, :8000) ──> PostgreSQL (optional)
                         images built and stored in Azure Container Registry
```

## 0. Accounts and tools
1. **Azure for Students:** sign up at azure.microsoft.com/free/students with your college email. It gives free
   credit and needs no credit card.
2. **Azure CLI** on your Mac: `brew install azure-cli`, then `az login`.

Docker is **not** needed locally. `az acr build` builds the images in the cloud.

## 1. First deployment (about 15 minutes)

```bash
./deploy/azure/deploy.sh
# optional extras:
#   GROQ_API_KEY=gsk_... ./deploy/azure/deploy.sh        # turn on the LLM copilot
#   WITH_POSTGRES=1 ./deploy/azure/deploy.sh             # add PostgreSQL + pgvector
```

The script prints the public dashboard URL at the end. The API needs about a minute after starting to load its
history.

The script creates these resources (all in resource group `upi-sentinel-rg`, region Central India):

| Resource | Purpose |
|---|---|
| Container Registry (Basic) | stores the two images |
| Container Apps environment | shared network and logging |
| `upi-sentinel-api` | 1 vCPU / 2 GiB, always 1 replica (holds the in-memory feature store) |
| `upi-sentinel-web` | 0.5 vCPU / 1 GiB, scales to zero when idle |
| PostgreSQL Flexible Server B1ms | only with `WITH_POSTGRES=1` |

**Cost:** the Container Registry and an always-on API replica use a small amount of credit each day, and
PostgreSQL costs more. Delete everything when you're done demoing:

```bash
az group delete -n upi-sentinel-rg --yes --no-wait
```

## 2. Continuous deployment from GitHub (optional)

`.github/workflows/deploy-azure.yml` rebuilds and rolls out both apps from GitHub Actions.

1. Create credentials scoped to the resource group:
   ```bash
   az ad sp create-for-rbac --name upi-sentinel-github --role contributor \
     --scopes /subscriptions/$(az account show --query id -o tsv)/resourceGroups/upi-sentinel-rg --json-auth
   ```
   Some student tenants don't allow creating service principals. If this fails, keep deploying with the script.
2. In GitHub, open **Settings → Secrets and variables → Actions**:
   - Secret `AZURE_CREDENTIALS`: the JSON printed above
   - Variable `AZURE_ACR`: your registry name (printed by the deploy script, e.g. `upisentinel1a2b3c4d`)
   - Variable `AZURE_AUTO_DEPLOY` = `true` to deploy on every push to `main`. Without it, run the workflow
     manually from the Actions tab.

## 3. Troubleshooting
- **Dashboard shows "API offline":** wait a minute for the API to finish loading, then check
  `az containerapp logs show -g upi-sentinel-rg -n upi-sentinel-api --follow`.
- **CORS errors in the browser console:** the script sets `SENTINEL_CORS_ORIGINS` to the dashboard URL. Re-run its
  last step if you renamed the apps.
- **Region not allowed on student subscription:** run with `LOCATION=southindia` (or another allowed region).
