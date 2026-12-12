#!/usr/bin/env bash
# Run in Azure Cloud Shell to see how the experiment on the VM is going.
RG=${RG:-rg-semantic-cache}; VM=${VM:-$(az vm list -g "$RG" --query "[0].name" -o tsv)}
az vm run-command invoke -g "$RG" -n "$VM" --command-id RunShellScript --query "value[0].message" -o tsv --scripts \
 "systemctl is-active semcache; echo; tail -n 25 /home/azureuser/semantic-cache-azure/results/console_output.txt; echo; ls /home/azureuser/semantic-cache-azure/results 2>/dev/null"
