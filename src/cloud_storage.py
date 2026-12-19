"""Cloud object storage used by every step: Amazon S3 (default) or Azure Blob Storage.

AWS (CLOUD=aws, the default): boto3 picks up the EC2 instance profile
(IAM role) automatically, so no access key is ever stored in code, .env or the repository.
The bucket keeps one prefix per stage:
    s3://$S3_BUCKET/raw/...        downloaded dataset
    s3://$S3_BUCKET/processed/...  cleaned and split dataset
    s3://$S3_BUCKET/results/...    experiment outputs (one folder per run date, plus latest/)

Azure (CLOUD=azure): the Phase-2 prototype that first ran on Azure Blob Storage.
"""
from __future__ import annotations

from pathlib import Path

from config import AWS_REGION, AZURE_CONN_STR, CLOUD, S3_BUCKET
from utils import get_logger

log = get_logger("storage")

# logical container -> S3 prefix
PREFIX = {"qqp-raw": "raw", "qqp-processed": "processed", "experiment-results": "results"}


# ------------------------------------------------------------------ Amazon S3
def _s3():
    if not S3_BUCKET:
        raise RuntimeError("S3_BUCKET is not set (the CloudFormation user data sets it on the EC2 instances).")
    import boto3
    return boto3.client("s3", region_name=AWS_REGION)


def _key(container: str, name: str) -> str:
    return f"{PREFIX.get(container, container)}/{name}"


# ------------------------------------------------------------------ Azure Blob (legacy)
def _blob():
    if not AZURE_CONN_STR:
        raise RuntimeError("AZURE_STORAGE_CONNECTION_STRING is not set.")
    from azure.storage.blob import BlobServiceClient
    return BlobServiceClient.from_connection_string(AZURE_CONN_STR)


def upload(local_path, container: str, blob_name: str | None = None) -> str:
    local_path = Path(local_path)
    name = blob_name or local_path.name
    if CLOUD == "aws":
        key = _key(container, name)
        _s3().upload_file(str(local_path), S3_BUCKET, key)
        url = f"s3://{S3_BUCKET}/{key}"
    else:
        svc = _blob()
        c = svc.get_container_client(container)
        if not c.exists():
            c.create_container()
        bc = svc.get_blob_client(container=container, blob=name)
        with open(local_path, "rb") as f:
            bc.upload_blob(f, overwrite=True)
        url = bc.url
    log.info("uploaded %s -> %s (%.1f MB)", local_path.name, url, local_path.stat().st_size / 1e6)
    return url


def download(container: str, blob_name: str, local_path) -> Path:
    local_path = Path(local_path)
    local_path.parent.mkdir(parents=True, exist_ok=True)
    if CLOUD == "aws":
        key = _key(container, blob_name)
        _s3().download_file(S3_BUCKET, key, str(local_path))
        src = f"s3://{S3_BUCKET}/{key}"
    else:
        bc = _blob().get_blob_client(container=container, blob=blob_name)
        with open(local_path, "wb") as f:
            f.write(bc.download_blob().readall())
        src = f"{container}/{blob_name}"
    log.info("downloaded %s -> %s", src, local_path)
    return local_path


def upload_dir(local_dir, container: str, prefix: str) -> int:
    n = 0
    for p in sorted(Path(local_dir).glob("*")):
        if p.is_file():
            upload(p, container, f"{prefix}/{p.name}")
            n += 1
    return n
