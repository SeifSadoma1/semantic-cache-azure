# Semantic Caching for Reducing Cost and Latency in Cloud-Hosted LLM Applications

CS489 Cloud Computing – Phase 2 prototype, deployed on **Amazon Web Services** (AWS Free plan account, region eu-north-1, Stockholm). The cloud-hosted LLM is the **Google Gemini API** (free tier). The whole AWS stack is created from one CloudFormation template, [`aws/cloudformation.yaml`](aws/cloudformation.yaml).

An earlier version of the same prototype ran on Microsoft Azure; those scripts are kept in `azure/` (set `CLOUD=azure` to use them).

## AWS architecture

| Layer | Service | What it does here |
|---|---|---|
| Network | VPC 10.0.0.0/16 in 2 Availability Zones | public subnets 10.0.0.0/24 and 10.0.2.0/24 (ALB, NAT gateway); private subnets 10.0.1.0/24 and 10.0.3.0/24 (all EC2) |
| | Internet gateway, NAT gateway, S3 gateway endpoint | public route to the IGW; private subnets reach the internet only through the NAT, and S3 through the endpoint |
| Compute | **EC2 worker** `m7i-flex.large` (2 vCPU, 8 GiB), Ubuntu 24.04, 30 GiB gp3 | runs the whole experiment (download, clean, embed, evaluate, live Gemini run), uploads results to S3, then **stops itself** |
| | **Auto Scaling group** of `c7i-flex.large` (2 vCPU, 4 GiB; launch template) across both AZs | serves the demo; target tracking keeps average CPU at 50 % (2 to 4 instances) |
| | **Application Load Balancer** | public entry point, health check `GET /health` |
| | **Lambda** `semcache-results-summary` | runs on every new `results/latest/summary.json`, publishes the headline metrics to CloudWatch and writes `lambda_report.json` |
| Storage | **S3** `semcache-<account>-<region>` | `raw/`, `processed/`, `results/<date>/`, `results/latest/`; Block Public Access on, versioning on, SSE-S3 |
| Security | IAM roles created by the stack (EC2 instance profile, Lambda role), SSM Parameter Store | least privilege (S3 access only to this bucket's raw/processed/results prefixes, read only the one SSM parameter); no access keys anywhere; the Gemini key is a SecureString read at boot; no SSH port open (admin via SSM Session Manager) |
| Monitoring | CloudWatch | dashboard `semcache`, log groups `/semcache/worker` and `/semcache/web`, alarms on unhealthy targets and slow lookups, custom metrics `SemCache/*` |

## Run it on AWS

1. Sign in to the AWS Console, open **CloudShell** (the stack is deployed in the CloudShell region, eu-north-1 Stockholm).
2. Deploy everything:
   ```bash
   git clone https://github.com/SeifSadoma1/semantic-cache-azure && cd semantic-cache-azure
   bash aws/deploy.sh          # asks once for the Gemini key (hidden), stores it in SSM, creates the stack
   ```
3. Follow the experiment run (about 45–60 minutes); the worker stops itself when it is done:
   ```bash
   bash aws/status.sh
   ```
4. Start the demo (2 web instances, one per AZ) and open the `DemoUrl` it prints:
   ```bash
   bash aws/demo.sh start
   ```
5. Show auto scaling under load (watch the CloudWatch dashboard `semcache`):
   ```bash
   python3 aws/load_test.py http://<DemoUrl> --minutes 10 --workers 48
   ```
6. Collect the evidence (results, S3 layout, instances, scaling activity, alarms, logs) into one zip:
   ```bash
   bash aws/collect.sh
   ```
7. Stop paying: `bash aws/demo.sh stop` after the demo, and `bash aws/delete.sh` at the end (the S3 bucket and its results are kept).

Every result JSON records the EC2 instance type, AZ, instance ID and AMI, read from the instance metadata service (IMDSv2).

## What it does

A semantic cache sits in front of the LLM. Each question is turned into an embedding (sentence-transformers). The cache then looks for the most similar question it has already answered (FAISS, cosine similarity). If that similarity is above a threshold, the stored answer is returned and no LLM call is made.

| | Embedding model | Threshold |
|---|---|---|
| **Baseline** | all-MiniLM-L6-v2 | fixed 0.80 (GPTCache style) |
| **Proposed** | MiniLM or bge-small-en-v1.5, whichever wins on validation | calibrated on the validation split so the false-hit rate stays ≤ 5% |

The evaluation uses **Quora Question Pairs** (≈404k labelled pairs). The first question of each pair is cached, and the second is sent as a new request. A hit counts as correct only if the matched question is a labelled duplicate of the request.

## Earlier Azure prototype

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
