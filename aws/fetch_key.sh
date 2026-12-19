#!/usr/bin/env bash
# Prints the Gemini key from SSM Parameter Store (SecureString) using the instance role.
# Retries for ~2 minutes; errors go to stderr (the user-data log), the key only to stdout.
cd "$(dirname "$0")/.."
for i in $(seq 1 12); do
  KEY=$(./venv/bin/python - <<'PY'
import sys, json, urllib.request, boto3
tok = urllib.request.urlopen(urllib.request.Request("http://169.254.169.254/latest/api/token", method="PUT",
      headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"}), timeout=3).read().decode()
region = urllib.request.urlopen(urllib.request.Request("http://169.254.169.254/latest/meta-data/placement/region",
         headers={"X-aws-ec2-metadata-token": tok}), timeout=3).read().decode()
try:
    print(boto3.client("ssm", region_name=region).get_parameter(Name="/semcache/gemini-api-key", WithDecryption=True)["Parameter"]["Value"].strip())
except Exception as e:
    print(f"SSM read failed ({region}): {type(e).__name__}: {e}", file=sys.stderr)
PY
)
  [ -n "$KEY" ] && { echo "$KEY"; exit 0; }
  sleep 10
done
exit 1
