#!/usr/bin/env bash
# Run in Azure Cloud Shell after the experiment finished: downloads all results
# from Blob Storage into ~/semcache_results.zip (then use Manage files -> Download).
source ~/semcache.env 2>/dev/null || true
RG=${RG:-rg-semantic-cache}
SA=${SA:-$(az storage account list -g "$RG" --query "[0].name" -o tsv)}
KEY=$(az storage account keys list -g "$RG" -n "$SA" --query "[0].value" -o tsv)
rm -rf ~/semcache_results && mkdir -p ~/semcache_results
az storage blob download-batch -d ~/semcache_results -s experiment-results --account-name "$SA" --account-key "$KEY" -o none
az storage blob list -c qqp-processed --account-name "$SA" --account-key "$KEY" -o table > ~/semcache_results/blob_listing_processed.txt
az storage blob list -c qqp-raw --account-name "$SA" --account-key "$KEY" -o table > ~/semcache_results/blob_listing_raw.txt
az vm show -d -g "$RG" -n "${VM:-$(az vm list -g "$RG" --query "[0].name" -o tsv)}" -o json > ~/semcache_results/vm_details.json
cd ~ && rm -f semcache_results.zip && zip -qr semcache_results.zip semcache_results
echo "Saved ~/semcache_results.zip ($(du -h semcache_results.zip | cut -f1)). Download it from the Cloud Shell toolbar: Manage files -> Download -> semcache_results.zip"
