#!/usr/bin/env bash
# Runs the full experiment on the Azure VM. Total time on Standard_B2s: roughly 40-60 minutes
# (most of it is waiting between free-tier Gemini calls in step 3).
set -euo pipefail
source venv/bin/activate
mkdir -p results
echo "=== 1/4 prepare data (download, clean, split, upload to Blob Storage) ==="
python src/prepare_data.py
echo "=== 2/4 offline cache evaluation (baseline vs proposed) ==="
python src/evaluate.py
echo "=== 3/4 live run against the Gemini API ==="
python src/live_llm.py
echo "=== 4/4 tables and figures ==="
python src/make_report.py
echo "All done. Results are in ./results and in the 'experiment-results' Blob container."
