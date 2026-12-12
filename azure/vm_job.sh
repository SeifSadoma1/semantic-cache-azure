#!/usr/bin/env bash
# Runs on the VM (started by deploy.sh): installs dependencies, then runs every experiment.
cd "$(dirname "$0")/.."
mkdir -p results
exec > >(tee -a results/console_output.txt) 2>&1
echo "=== job started $(date -u) on $(hostname) ==="
if [ ! -d venv ]; then
  python3 -m venv venv
  ./venv/bin/pip install -q --upgrade pip
  ./venv/bin/pip install -q torch --index-url https://download.pytorch.org/whl/cpu
  ./venv/bin/pip install -q -r requirements.txt
fi
./run_all.sh
echo "=== job finished $(date -u) ==="
