# Semantic Caching for Reducing Cost and Latency in Cloud-Hosted LLM Applications

CS489 Cloud Computing – Phase 2 prototype. Runs on **Microsoft Azure** (Azure for Students) and uses the **Google Gemini API** (free tier) as the cloud-hosted LLM. Running it costs nothing: the Azure resources are paid from the free student credit and the Gemini calls use the free tier.

## What it does

A semantic cache sits in front of the LLM. Each question is turned into an embedding (sentence-transformers). The cache then looks for the most similar question it has already answered (FAISS, cosine similarity). If that similarity is above a threshold, the stored answer is returned and no LLM call is made.

| | Embedding model | Threshold |
|---|---|---|
| **Baseline** | all-MiniLM-L6-v2 | fixed 0.80 (GPTCache style) |
| **Proposed** | MiniLM or bge-small-en-v1.5, whichever wins on validation | calibrated on the validation split so the false-hit rate stays ≤ 5% |

The evaluation uses **Quora Question Pairs** (≈404k labelled pairs). The first question of each pair is cached, and the second is sent as a new request. A hit counts as correct only if the matched question is a labelled duplicate of the request.

## Architecture

```
Laptop ──SSH──► Azure VM (Ubuntu, Standard_B2s)
                 ├─ prepare_data.py ── download QQP (Hugging Face) ─► clean/split ─► Azure Blob Storage (qqp-raw, qqp-processed)
                 ├─ evaluate.py ────── embeddings + FAISS cache, baseline vs proposed, latency, thread scaling
                 ├─ live_llm.py ────── real requests: cache hit → stored answer, miss → Gemini API (Google Cloud)
                 ├─ make_report.py ─── tables + figures ─► Azure Blob Storage (experiment-results)
                 └─ demo_server.py ─── FastAPI web demo (opened through an SSH tunnel)
```

## Azure setup (once)

1. **Activate Azure for Students** at https://azure.microsoft.com/free/students with your university e-mail. No credit card is needed.
2. **Create a resource group**, e.g. `rg-semantic-cache`, in a region your subscription allows (e.g. *East US* or *UAE North*).
3. **Create a storage account**:
   - Settings: Standard, LRS, public blob access *disabled*.
   - Then open *Security + networking → Access keys* and copy the **connection string**.
4. **Create a virtual machine**:
   - Image: Ubuntu Server 22.04/24.04 LTS.
   - Size: **Standard_B2s** (2 vCPU, 4 GiB).
   - Authentication: SSH public key.
   - Inbound ports: SSH (22) only.
5. **Get a Gemini API key** at https://aistudio.google.com/apikey. The free tier needs no card.

## Run on the VM

```bash
ssh azureuser@<VM_PUBLIC_IP>
git clone <YOUR_REPO_URL> semantic-cache-azure && cd semantic-cache-azure
./setup_vm.sh
cp .env.example .env && nano .env        # paste the connection string and the Gemini key
./run_all.sh 2>&1 | tee results/console_output.txt
```

The results are saved in `results/` and also uploaded to the `experiment-results` container. Every JSON file records the Azure VM size and region, read from the Azure Instance Metadata Service.

| File | Contents |
|---|---|
| `preprocessing_stats.json` | Row counts after each cleaning step |
| `eval_results.json` | All metrics, threshold sweeps, 95% bootstrap CIs, lookup latency, thread scaling |
| `live_results.json`, `live_requests.csv` | Real Gemini latencies and token counts |
| `summary.md`, `table_results.csv` | The comparison table for the report |
| `fig_*.png` | Figures for the report |

## Live demo

```bash
# on the VM (after run_all.sh)
source venv/bin/activate
uvicorn demo_server:app --app-dir src --host 127.0.0.1 --port 8000
# on your laptop
ssh -L 8000:localhost:8000 azureuser@<VM_PUBLIC_IP>
# open http://localhost:8000
```

Ask a question, then ask the same thing in other words. The second answer comes from the cache in a few milliseconds.

## After the experiments

**Stop (deallocate) the VM** in the Azure portal so it stops using credit. Keep the storage account, since the results live there.

## Reproducibility

- Seed 42 for all sampling.
- 70/15/15 stratified split.
- 10,000 validation pairs and 10,000 test pairs.
- Threshold grid from 0.50 to 0.99, step 0.01.
- Library versions are written to every results file.

All settings are in `src/config.py`.

## Local smoke test (no Azure, no API key)

```bash
python src/prepare_data.py --tsv quora_sample.tsv --no-cloud
python src/evaluate.py --smoke --no-cloud
python src/live_llm.py --smoke --dry-run --no-cloud
python src/make_report.py --no-cloud
```

Smoke-test outputs are stamped "SMOKE TEST – NOT REAL RESULTS". They only check that the code runs.
