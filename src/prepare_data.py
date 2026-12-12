"""Step 1: download Quora Question Pairs, clean it, split it, and store it in Azure Blob Storage.

Usage:
    python src/prepare_data.py                 # download from Hugging Face, upload to Azure
    python src/prepare_data.py --tsv FILE      # use the Kaggle/Quora TSV instead
    python src/prepare_data.py --no-cloud      # local smoke test only (no upload)
"""
import argparse
import re

import numpy as np
import pandas as pd

import cloud_storage as blob
from config import (CONTAINER_PROCESSED, CONTAINER_RAW, HF_DATASET, PREP_STATS_FILE,
                    PROCESSED_FILE, RAW_FILE, SEED, SPLIT_RATIOS)
from utils import Timer, environment_info, get_logger, save_json, set_seed

log = get_logger("prepare")


def load_raw(tsv: str | None) -> pd.DataFrame:
    if tsv:
        df = pd.read_csv(tsv, sep="\t", quoting=3, on_bad_lines="skip")
        df = df.rename(columns={"is_duplicate": "label"})[["question1", "question2", "label"]]
        df["source_split"] = "tsv"
        return df
    from datasets import load_dataset
    ds = load_dataset(*HF_DATASET)
    parts = []
    for split in ("train", "validation"):  # the GLUE test split has no labels
        d = ds[split].to_pandas()[["question1", "question2", "label"]]
        d["source_split"] = split
        parts.append(d)
    return pd.concat(parts, ignore_index=True)


_ws = re.compile(r"\s+")
_punct = re.compile(r"[^\w\s]")


def clean_text(s: str) -> str:
    return _ws.sub(" ", str(s)).strip()


def norm_key(s: str) -> str:
    """Key used to decide that two question strings are the same question."""
    return _ws.sub(" ", _punct.sub(" ", s.lower())).strip()


class UnionFind:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def preprocess(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    stats = {"raw_rows": len(df)}

    df = df.dropna(subset=["question1", "question2", "label"]).copy()
    stats["after_drop_missing"] = len(df)

    df["question1"] = df["question1"].map(clean_text)
    df["question2"] = df["question2"].map(clean_text)
    df = df[(df["question1"].str.len() >= 3) & (df["question2"].str.len() >= 3)]
    stats["after_drop_empty_or_too_short"] = len(df)

    df["label"] = pd.to_numeric(df["label"], errors="coerce")
    df = df[df["label"].isin([0, 1])].copy()
    df["label"] = df["label"].astype(int)
    stats["after_drop_invalid_label"] = len(df)

    df["k1"] = df["question1"].map(norm_key)
    df["k2"] = df["question2"].map(norm_key)
    df = df[df["k1"] != df["k2"]]  # identical questions are trivial, not a semantic-cache case
    stats["after_drop_identical_pairs"] = len(df)

    # same unordered pair appearing more than once
    df["pair_key"] = np.where(df["k1"] < df["k2"], df["k1"] + "||" + df["k2"], df["k2"] + "||" + df["k1"])
    conflicting = df.groupby("pair_key")["label"].nunique()
    conflicting = set(conflicting[conflicting > 1].index)
    df = df[~df["pair_key"].isin(conflicting)]
    stats["conflicting_label_pairs_removed"] = len(conflicting)
    df = df.drop_duplicates(subset="pair_key")
    stats["after_drop_duplicate_pairs"] = len(df)

    # question ids from normalised text, and duplicate clusters from the label-1 pairs
    keys = pd.unique(pd.concat([df["k1"], df["k2"]]))
    kid = {k: i for i, k in enumerate(keys)}
    df["qid1"] = df["k1"].map(kid)
    df["qid2"] = df["k2"].map(kid)
    uf = UnionFind(len(keys))
    for a, b in df.loc[df["label"] == 1, ["qid1", "qid2"]].itertuples(index=False):
        uf.union(a, b)
    df["cid1"] = df["qid1"].map(uf.find)
    df["cid2"] = df["qid2"].map(uf.find)
    stats["unique_questions"] = len(keys)
    stats["duplicate_clusters_size_ge2"] = int((pd.Series([uf.find(i) for i in range(len(keys))]).value_counts() > 1).sum())

    # stratified train / validation / test split
    rng = np.random.default_rng(SEED)
    df = df.reset_index(drop=True)
    split = np.empty(len(df), dtype=object)
    for lab in (0, 1):
        idx = df.index[df["label"] == lab].to_numpy().copy()
        rng.shuffle(idx)
        n_tr = int(len(idx) * SPLIT_RATIOS[0])
        n_va = int(len(idx) * SPLIT_RATIOS[1])
        split[idx[:n_tr]] = "train"
        split[idx[n_tr:n_tr + n_va]] = "validation"
        split[idx[n_tr + n_va:]] = "test"
    df["split"] = split

    out = df[["question1", "question2", "label", "qid1", "qid2", "cid1", "cid2", "split"]]
    stats["final_rows"] = len(out)
    stats["duplicate_ratio"] = round(float(out["label"].mean()), 4)
    stats["split_counts"] = out["split"].value_counts().to_dict()
    stats["avg_question_words"] = round(float(pd.concat([out.question1, out.question2]).str.split().str.len().mean()), 2)
    return out, stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tsv", help="path to quora_duplicate_questions.tsv (optional)")
    ap.add_argument("--no-cloud", action="store_true", help="skip Azure upload (smoke test only)")
    args = ap.parse_args()
    set_seed()

    with Timer() as t_load:
        raw = load_raw(args.tsv)
    raw.to_parquet(RAW_FILE, index=False)
    log.info("raw data: %d rows (%.1fs)", len(raw), t_load.seconds)

    with Timer() as t_prep:
        df, stats = preprocess(raw)
    df.to_parquet(PROCESSED_FILE, index=False)
    log.info("processed data: %d rows (%.1fs)", len(df), t_prep.seconds)
    for k, v in stats.items():
        log.info("  %s: %s", k, v)

    stats.update({"load_seconds": round(t_load.seconds, 2), "preprocess_seconds": round(t_prep.seconds, 2),
                  "raw_file_mb": round(RAW_FILE.stat().st_size / 1e6, 2),
                  "processed_file_mb": round(PROCESSED_FILE.stat().st_size / 1e6, 2),
                  "environment": environment_info()})

    if not args.no_cloud:
        stats["blob_raw_url"] = blob.upload(RAW_FILE, CONTAINER_RAW)
        stats["blob_processed_url"] = blob.upload(PROCESSED_FILE, CONTAINER_PROCESSED)
    else:
        log.warning("--no-cloud: data NOT uploaded to Azure (smoke test only)")
    save_json(stats, PREP_STATS_FILE)
    log.info("done -> %s", PREP_STATS_FILE)


if __name__ == "__main__":
    main()
