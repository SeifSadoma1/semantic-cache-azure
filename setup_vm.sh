#!/usr/bin/env bash
# One-time setup on a fresh Ubuntu 22.04/24.04 Azure VM.
set -euo pipefail
sudo apt-get update -y
sudo apt-get install -y python3-venv python3-pip git
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
# CPU-only PyTorch (much smaller than the default CUDA build)
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
echo "Setup done. Now: cp .env.example .env && nano .env"
