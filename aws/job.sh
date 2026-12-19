#!/usr/bin/env bash
# Runs on the EC2 worker (started by its CloudFormation user data): installs dependencies, then runs the experiments.
# Usage: job.sh [all|from-eval|from-live]   (default: all)
cd "$(dirname "$0")/.."
MODE=${1:-all}
mkdir -p results
exec > >(tee -a results/console_output.txt) 2>&1
echo "=== job ($MODE) started $(date -u) on $(hostname) ==="
if [ ! -d venv ]; then
  python3 -m venv venv
  ./venv/bin/pip install -q --upgrade pip
  ./venv/bin/pip install -q torch --index-url https://download.pytorch.org/whl/cpu
  ./venv/bin/pip install -q -r requirements.txt
fi
source venv/bin/activate
set -e
[ "$MODE" = "all" ] && { echo "=== 1/4 prepare data ==="; python src/prepare_data.py; }
[ "$MODE" = "all" ] || [ "$MODE" = "from-eval" ] && { echo "=== 2/4 offline evaluation ==="; python src/evaluate.py; }
echo "=== 3/4 live run against the Gemini API ==="; python src/live_llm.py
echo "=== 4/4 tables and figures ==="; python src/make_report.py
echo "=== job finished $(date -u) ==="
