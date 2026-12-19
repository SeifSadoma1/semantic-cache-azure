#!/usr/bin/env bash
# Runs ON the worker (sent by aws/rerun_live.sh through SSM Run Command, as root).
# Re-reads the Gemini key from SSM, then runs only the live LLM step and the report, uploads results, stops.
cd /home/ubuntu/app
exec >> /var/log/semcache-userdata.log 2>&1
echo "=== rerun (live + report) start $(date -u)"
sudo -u ubuntu git pull -q
REGION=$(sudo -u ubuntu ./venv/bin/python -c "import sys; sys.path.insert(0,'src'); import utils; print(utils.aws_ec2_metadata().get('region',''))")
KEY=$(./venv/bin/python - "$REGION" <<'PY'
import sys, boto3
try:
    v = boto3.client("ssm", region_name=sys.argv[1]).get_parameter(Name="/semcache/gemini-api-key", WithDecryption=True)["Parameter"]["Value"]
    print(v.strip())
except Exception as e:
    print(f"SSM read failed: {type(e).__name__}: {e}", file=sys.stderr)
PY
)
if [ -z "$KEY" ]; then echo "ERROR: no Gemini key, see the SSM error above"; sleep 60; shutdown -h now; exit 1; fi
echo "Gemini key read from SSM (length ${#KEY})"
sed -i '/^GEMINI_API_KEY=/d' .env && printf 'GEMINI_API_KEY=%s\n' "$KEY" >> .env && unset KEY
sudo -u ubuntu bash aws/job.sh from-live
sudo -u ubuntu ./venv/bin/python -c "import sys; sys.path.insert(0, 'src'); import cloud_storage as c; c.upload_dir('results', 'experiment-results', 'latest')"
echo "=== rerun done $(date -u); stopping the worker"
sleep 90
shutdown -h now
