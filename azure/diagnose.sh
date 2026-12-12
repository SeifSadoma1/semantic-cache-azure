#!/usr/bin/env bash
# Prints the real reason Azure refused to create the VM.
RG=rg-semantic-cache
echo "== az version =="; az version --query '"azure-cli"' -o tsv
echo "== Failed deployment operations (real error messages) =="
for d in $(az deployment group list -g $RG --query "[?properties.provisioningState=='Failed'].name" -o tsv | head -3); do
  az deployment operation group list -g $RG -n "$d" \
    --query "[?properties.provisioningState=='Failed'].[properties.targetResource.resourceType, properties.statusMessage.error.code, properties.statusMessage.error.message]" -o tsv | cut -c1-400
done
echo "== Activity log errors (last 2h) =="
az monitor activity-log list -g $RG --offset 2h --query "[?level=='Error'].[operationName.localizedValue, properties.statusMessage]" -o tsv 2>/dev/null | cut -c1-400 | head -8
for r in francecentral polandcentral uaenorth; do
  echo "== Core quota in $r =="
  az vm list-usage -l $r --query "[?contains(name.value,'cores') || contains(name.value,'BS') || contains(name.value,'DSv3') || contains(name.value,'PublicIP')].[name.localizedValue, currentValue, limit]" -o tsv 2>/dev/null | grep -iE "Total Regional|BS Family|DSv3|Public" | head -5
done
echo "== Test create with full error =="
az vm create -g $RG -n vm-test-diag -l francecentral --image Ubuntu2204 --size Standard_B2s \
  --admin-username azureuser --generate-ssh-keys --public-ip-sku Standard --nsg-rule SSH --no-wait 2>&1 | grep -v '^WARNING' | tail -5
sleep 20
az deployment group list -g $RG --query "[?contains(name,'vm-test-diag') || contains(name,'vm_deploy')].[name, properties.provisioningState, properties.error.details[0].message]" -o tsv | cut -c1-400
