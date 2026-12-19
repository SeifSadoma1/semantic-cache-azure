"""Shared helpers: logging, seeding, environment capture, JSON I/O."""
import json
import logging
import os
import platform
import random
import socket
import sys
import time
import urllib.request
from datetime import datetime, timezone

import numpy as np

from config import RESULTS_DIR, SEED


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s | %(name)s | %(levelname)s | %(message)s")
    for h in (logging.StreamHandler(sys.stdout), logging.FileHandler(RESULTS_DIR / "run_log.txt")):
        h.setFormatter(fmt)
        logger.addHandler(h)
    return logger


def set_seed(seed: int = SEED) -> None:
    random.seed(seed)
    np.random.seed(seed)
    os.environ["PYTHONHASHSEED"] = str(seed)
    try:
        import torch
        torch.manual_seed(seed)
    except ImportError:
        pass


def azure_vm_metadata() -> dict:
    """Ask the Azure Instance Metadata Service which VM we are running on.

    Only reachable from inside an Azure VM, so a non-empty result is evidence
    that the experiment really ran on Azure.
    """
    url = "http://169.254.169.254/metadata/instance/compute?api-version=2021-02-01"
    req = urllib.request.Request(url, headers={"Metadata": "true"})
    try:
        with urllib.request.urlopen(req, timeout=2) as r:
            m = json.load(r)
        return {k: m.get(k) for k in ("vmSize", "location", "osType", "name", "resourceGroupName")}
    except Exception:
        return {}


def aws_ec2_metadata() -> dict:
    """Ask the EC2 Instance Metadata Service (IMDSv2) which instance we are running on.

    Only reachable from inside an EC2 instance, so a non-empty result is evidence
    that the experiment really ran on AWS.
    """
    base = "http://169.254.169.254/latest"
    try:
        tok_req = urllib.request.Request(f"{base}/api/token", method="PUT",
                                         headers={"X-aws-ec2-metadata-token-ttl-seconds": "300"})
        with urllib.request.urlopen(tok_req, timeout=2) as r:
            token = r.read().decode()
        out = {}
        for key, path in (("instance_type", "instance-type"), ("instance_id", "instance-id"),
                          ("availability_zone", "placement/availability-zone"), ("region", "placement/region"),
                          ("ami_id", "ami-id")):
            req = urllib.request.Request(f"{base}/meta-data/{path}", headers={"X-aws-ec2-metadata-token": token})
            with urllib.request.urlopen(req, timeout=2) as r:
                out[key] = r.read().decode()
        return out
    except Exception:
        return {}


def cloud_label() -> str:
    """Short text for pages and figures, e.g. 't3.large / us-east-1a'."""
    m = aws_ec2_metadata()
    if m:
        return f"EC2 {m['instance_type']} / {m['availability_zone']}"
    a = azure_vm_metadata()
    if a:
        return f"Azure VM {a.get('vmSize')} / {a.get('location')}"
    return "local"


def environment_info() -> dict:
    info = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "hostname": socket.gethostname(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "aws_ec2": aws_ec2_metadata(),
        "azure_vm": azure_vm_metadata(),
        "seed": SEED,
    }
    libs = {}
    for mod in ("numpy", "pandas", "faiss", "sentence_transformers", "torch", "sklearn", "google.genai"):
        try:
            m = __import__(mod, fromlist=["__version__"])
            libs[mod] = getattr(m, "__version__", "?")
        except ImportError:
            pass
    info["libraries"] = libs
    return info


def save_json(obj, path) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False, default=float)


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class Timer:
    def __enter__(self):
        self.t0 = time.perf_counter()
        return self

    def __exit__(self, *a):
        self.seconds = time.perf_counter() - self.t0
