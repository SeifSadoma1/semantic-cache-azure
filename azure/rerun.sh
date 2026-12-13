#!/usr/bin/env bash
# Run in Azure Cloud Shell: updates the code on the VM and reruns part of the experiment.
#   curl -sL .../azure/rerun.sh | bash -s from-live     (default)  live LLM run + report
#   curl -sL .../azure/rerun.sh | bash -s from-eval     evaluation + live run + report
MODE=${1:-from-live}
RG=${RG:-rg-semantic-cache}; VM=${VM:-$(az vm list -g "$RG" --query "[0].name" -o tsv)}
az vm start -g "$RG" -n "$VM" -o none
az vm run-command invoke -g "$RG" -n "$VM" --command-id RunShellScript --query "value[0].message" -o tsv --scripts "
cd /home/azureuser/semantic-cache-azure && sudo -u azureuser git pull -q
sed -i '/^GEMINI_MODEL=/d' .env
systemctl stop semcache 2>/dev/null; systemctl reset-failed semcache 2>/dev/null
systemd-run --unit=semcache --uid=azureuser --working-directory=/home/azureuser/semantic-cache-azure /bin/bash azure/vm_job.sh $MODE
echo started $MODE"
echo "Started ($MODE). Check with: curl -sL https://raw.githubusercontent.com/SeifSadoma1/semantic-cache-azure/main/azure/status.sh | bash"
