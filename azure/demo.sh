#!/usr/bin/env bash
# Run in Azure Cloud Shell. "bash demo.sh start" opens the web demo, "bash demo.sh stop" closes it.
RG=${RG:-rg-semantic-cache}; VM=${VM:-$(az vm list -g "$RG" --query "[0].name" -o tsv)}
if [ "${1:-start}" = "start" ]; then
  az vm start -g "$RG" -n "$VM" -o none
  az vm open-port -g "$RG" -n "$VM" --port 8000 --priority 1010 -o none
  az vm run-command invoke -g "$RG" -n "$VM" --command-id RunShellScript -o none --scripts \
   "systemctl stop semdemo 2>/dev/null; systemctl reset-failed semdemo 2>/dev/null; cd /home/azureuser/semantic-cache-azure && systemd-run --unit=semdemo --uid=azureuser --working-directory=/home/azureuser/semantic-cache-azure ./venv/bin/uvicorn demo_server:app --app-dir src --host 0.0.0.0 --port 8000"
  IP=$(az vm show -d -g "$RG" -n "$VM" --query publicIps -o tsv)
  echo "Demo running: open http://$IP:8000  (wait ~30 s for the model to load)"
else
  az vm run-command invoke -g "$RG" -n "$VM" --command-id RunShellScript -o none --scripts "systemctl stop semdemo"
  az network nsg rule delete -g "$RG" --nsg-name "${VM}NSG" -n open-port-8000 2>/dev/null || true
  az vm deallocate -g "$RG" -n "$VM" -o none
  echo "Demo stopped, port closed, VM deallocated (no more credit used by the VM)."
fi
