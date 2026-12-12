#!/usr/bin/env bash
# Run this ONCE in Azure Cloud Shell (Bash). It creates every Azure resource the
# project needs and starts the experiment on the VM. Nothing here costs real
# money on an Azure for Students subscription (it uses the free credit).
#
#   curl -sL https://raw.githubusercontent.com/SeifSadoma1/semantic-cache-azure/main/azure/deploy.sh -o deploy.sh && bash deploy.sh
set -uo pipefail

RG="rg-semantic-cache"
VM="vm-semantic-cache"
REPO="https://github.com/SeifSadoma1/semantic-cache-azure.git"
REGIONS=(${REGIONS:-eastus westeurope northeurope swedencentral francecentral uaenorth centralus westus2})
SIZES=(Standard_B2s Standard_B2ms Standard_D2s_v3 Standard_D2as_v5)

echo "Paste your Gemini API key (from aistudio.google.com/apikey) and press Enter:"
read -rs GEMINI_API_KEY; echo
[ -z "$GEMINI_API_KEY" ] && { echo "No key given, stopping."; exit 1; }

echo "== Registering resource providers (first time only, ~1-2 min) =="
for p in Microsoft.Storage Microsoft.Compute Microsoft.Network; do az provider register -n "$p" --wait -o none; done

SA="semcache$(tr -dc 'a-z0-9' </dev/urandom | head -c 8)"
LOC=""
for r in "${REGIONS[@]}"; do
  echo "== Trying region $r =="
  az group create -n "$RG" -l "$r" -o none 2>/dev/null || true
  if az storage account create -n "$SA" -g "$RG" -l "$r" --sku Standard_LRS --kind StorageV2 \
       --allow-blob-public-access false --min-tls-version TLS1_2 -o none 2>/tmp/sa_err; then
    LOC="$r"; break
  fi
  echo "   storage not allowed in $r: $(grep -o '"message": *"[^"]*' /tmp/sa_err | head -1 | cut -c1-160)"
done
[ -z "$LOC" ] && { echo "Could not create a storage account in any region. Send the messages above to Claude."; exit 1; }
echo "== Storage account $SA created in $LOC =="
CONN=$(az storage account show-connection-string -n "$SA" -g "$RG" -o tsv)

SIZE=""
for s in "${SIZES[@]}"; do
  echo "== Creating VM ($s) in $LOC, takes ~2 min =="
  if az vm create -g "$RG" -n "$VM" -l "$LOC" --image Ubuntu2204 --size "$s" \
       --admin-username azureuser --generate-ssh-keys --public-ip-sku Standard \
       --nsg-rule SSH -o none 2>/tmp/vm_err; then
    SIZE="$s"; break
  fi
  echo "   $s not available: $(grep -o '"message": *"[^"]*' /tmp/vm_err | head -1 | cut -c1-160)"
  az vm delete -g "$RG" -n "$VM" --yes -o none 2>/dev/null || true
done
[ -z "$SIZE" ] && { echo "Could not create a VM. Send the messages above to Claude."; exit 1; }
echo "== VM $VM ($SIZE) is running =="

cat > /tmp/start_job.sh <<INNER
#!/bin/bash
set -e
apt-get update -y -qq && apt-get install -y -qq git python3-venv python3-pip >/dev/null
cd /home/azureuser
[ -d semantic-cache-azure ] || sudo -u azureuser git clone -q $REPO
cd semantic-cache-azure && sudo -u azureuser git pull -q || true
cat > .env <<ENV
AZURE_STORAGE_CONNECTION_STRING=$CONN
GEMINI_API_KEY=$GEMINI_API_KEY
GEMINI_MODEL=\${GEMINI_MODEL:-gemini-2.5-flash-lite}
ENV
chown azureuser:azureuser .env && chmod 600 .env
systemctl stop semcache 2>/dev/null || true; systemctl reset-failed semcache 2>/dev/null || true
systemd-run --unit=semcache --uid=azureuser --working-directory=/home/azureuser/semantic-cache-azure \
  /bin/bash azure/vm_job.sh
echo "experiment started"
INNER
echo "== Starting the experiment on the VM =="
az vm run-command invoke -g "$RG" -n "$VM" --command-id RunShellScript --scripts @/tmp/start_job.sh \
  --query "value[0].message" -o tsv
rm -f /tmp/start_job.sh

cat > ~/semcache.env <<ENV
RG=$RG
VM=$VM
SA=$SA
LOC=$LOC
SIZE=$SIZE
ENV
echo
echo "================================================================"
echo " Done. Region: $LOC  VM size: $SIZE  Storage account: $SA"
echo " The experiment now runs on the VM by itself (about 45-60 min)."
echo " Check progress any time with:  bash ~/azure_status.sh"
echo "================================================================"
for f in status.sh collect.sh demo.sh; do curl -sL https://raw.githubusercontent.com/SeifSadoma1/semantic-cache-azure/main/azure/$f -o ~/azure_$f; done
