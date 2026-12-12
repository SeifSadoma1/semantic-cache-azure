"""Thin wrapper around Azure Blob Storage.

Authentication uses the storage-account connection string from the
AZURE_STORAGE_CONNECTION_STRING environment variable (kept in .env, never in code).
"""
from pathlib import Path

from config import AZURE_CONN_STR
from utils import get_logger

log = get_logger("blob")


def _service():
    if not AZURE_CONN_STR:
        raise RuntimeError(
            "AZURE_STORAGE_CONNECTION_STRING is not set. Put it in .env "
            "(or pass --no-cloud for a local smoke test only)."
        )
    from azure.storage.blob import BlobServiceClient
    return BlobServiceClient.from_connection_string(AZURE_CONN_STR)


def ensure_container(name: str) -> None:
    svc = _service()
    c = svc.get_container_client(name)
    if not c.exists():
        c.create_container()  # private by default (no public access)
        log.info("created container %s", name)


def upload(local_path, container: str, blob_name: str | None = None) -> str:
    local_path = Path(local_path)
    blob_name = blob_name or local_path.name
    ensure_container(container)
    bc = _service().get_blob_client(container=container, blob=blob_name)
    with open(local_path, "rb") as f:
        bc.upload_blob(f, overwrite=True)
    url = bc.url
    log.info("uploaded %s -> %s (%.1f MB)", local_path.name, url, local_path.stat().st_size / 1e6)
    return url


def download(container: str, blob_name: str, local_path) -> Path:
    local_path = Path(local_path)
    local_path.parent.mkdir(parents=True, exist_ok=True)
    bc = _service().get_blob_client(container=container, blob=blob_name)
    with open(local_path, "wb") as f:
        f.write(bc.download_blob().readall())
    log.info("downloaded %s/%s -> %s", container, blob_name, local_path)
    return local_path


def upload_dir(local_dir, container: str, prefix: str) -> int:
    n = 0
    for p in sorted(Path(local_dir).glob("*")):
        if p.is_file():
            upload(p, container, f"{prefix}/{p.name}")
            n += 1
    return n
