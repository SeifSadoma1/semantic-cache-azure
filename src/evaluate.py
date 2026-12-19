"""Step 2: offline evaluation of the semantic cache (baseline vs proposed).

Workload (built from Quora Question Pairs):
  * the first question of every sampled pair is put in the cache;
  * the second question of every pair is sent as a new request;
  * the cache returns the most similar stored question (FAISS, cosine);
  * a hit is CORRECT if the matched question belongs to the same duplicate
    cluster as the request (clusters come from the human labels), otherwise
    it is a FALSE HIT (the user would get the answer to a different question).

Baseline : all-MiniLM-L6-v2 with a fixed threshold of 0.80 (GPTCache style).
Proposed : threshold calibrated on the validation split for a target false-hit
           rate (5%); both embedding models are calibrated and the one with the
           higher validation hit rate is selected.

Usage:
    python src/evaluate.py              # real run on the EC2 instance
    python src/evaluate.py --smoke      # tiny local test with a TF-IDF stand-in embedder
"""
import argparse
import os

import numpy as np
import pandas as pd

import cloud_storage as blob
from cache import SemanticCache
from config import (BASELINE_MODEL, BASELINE_THRESHOLD, CONTAINER_PROCESSED, CONTAINER_RESULTS,
                    LATENCY_QUERIES, MODELS, PROCESSED_FILE, PROPOSED_MODEL, RESULTS_DIR,
                    SCALING_TEXTS, SEED, TARGET_FALSE_HIT_RATE, TEST_PAIRS, THRESHOLD_GRID,
                    VAL_PAIRS)
from embeddings import Embedder, short_name
from utils import Timer, environment_info, get_logger, save_json, set_seed

log = get_logger("evaluate")


# ------------------------------------------------------------------ workload
def build_workload(df: pd.DataFrame, split: str, n_pairs: int, seed: int) -> dict:
    d = df[df["split"] == split]
    d = d.sample(n=min(n_pairs, len(d)), random_state=seed).reset_index(drop=True)
    cache = d.drop_duplicates("qid1")[["qid1", "question1", "cid1"]].reset_index(drop=True)
    cache_cids = set(cache["cid1"])
    return {
        "pairs": d,
        "cache_texts": cache["question1"].tolist(),
        "cache_cids": cache["cid1"].to_numpy(),
        "query_texts": d["question2"].tolist(),
        "query_cids": d["cid2"].to_numpy(),
        "reusable": d["cid2"].isin(cache_cids).to_numpy(),  # a correct answer exists in the cache
    }


def score_workload(embedder, w: dict) -> dict:
    with Timer() as t:
        cemb = embedder.encode(w["cache_texts"])
        qemb = embedder.encode(w["query_texts"])
    cache = SemanticCache(embedder, threshold=1.0)
    cache.add(w["cache_texts"], embeddings=cemb)
    sims, idx = cache.nearest(qemb)
    correct = w["cache_cids"][idx] == w["query_cids"]
    return {"sims": sims, "correct": correct, "reusable": w["reusable"],
            "embed_seconds": t.seconds, "n_texts": len(w["cache_texts"]) + len(w["query_texts"])}


def metrics_at(sims, correct, reusable, tau: float) -> dict:
    hit = sims >= tau
    n, hits = len(sims), int(hit.sum())
    good = int((hit & correct).sum())
    bad = hits - good
    return {
        "threshold": tau,
        "requests": n,
        "hits": hits,
        "hit_rate": hits / n,
        "correct_hits": good,
        "correct_hit_rate": good / n,                         # share of requests served correctly from cache
        "false_hits": bad,
        "false_hit_rate": bad / hits if hits else 0.0,        # share of served cache answers that are wrong
        "wrong_answer_rate": bad / n,                         # share of ALL requests answered wrongly
        "reuse_recall": good / max(int(reusable.sum()), 1),   # share of reusable requests actually reused
    }


def sweep(s: dict) -> list[dict]:
    return [metrics_at(s["sims"], s["correct"], s["reusable"], t) for t in THRESHOLD_GRID]


def calibrate(val_sweep: list[dict], target: float) -> float:
    ok = [m for m in val_sweep if m["hits"] > 0 and m["false_hit_rate"] <= target]
    if not ok:
        return max(THRESHOLD_GRID)
    best = max(ok, key=lambda m: (m["hit_rate"], -m["threshold"]))
    return best["threshold"]


def bootstrap_ci(s: dict, tau: float, b: int = 1000, seed: int = SEED) -> dict:
    rng = np.random.default_rng(seed)
    n = len(s["sims"])
    vals = {"hit_rate": [], "false_hit_rate": []}
    for _ in range(b):
        i = rng.integers(0, n, n)
        m = metrics_at(s["sims"][i], s["correct"][i], s["reusable"][i], tau)
        vals["hit_rate"].append(m["hit_rate"])
        vals["false_hit_rate"].append(m["false_hit_rate"])
    return {k: [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))] for k, v in vals.items()}


# ------------------------------------------------------------------ cloud performance
def lookup_latency(embedder, w: dict, tau: float, n: int) -> dict:
    cache = SemanticCache(embedder, threshold=tau)
    cache.add(w["cache_texts"])
    qs = w["query_texts"][:n]
    for q in qs[:20]:  # warm-up
        cache.lookup(q)
    ms = np.array([cache.lookup(q)[4] for q in qs])
    return {"queries": len(qs), "cache_entries": len(w["cache_texts"]), "mean_ms": float(ms.mean()),
            "p50_ms": float(np.percentile(ms, 50)), "p95_ms": float(np.percentile(ms, 95))}


def thread_scaling(model_name: str, texts: list[str], smoke: bool) -> list[dict]:
    if smoke:
        return []
    import torch
    out = []
    max_t = os.cpu_count() or 1
    threads = sorted({t for t in (1, 2, 4, 8) if t <= max_t} | {max_t})
    for t in threads:
        torch.set_num_threads(t)
        emb = Embedder(model_name)
        emb.encode(texts[:64])  # warm-up
        with Timer() as tm:
            emb.encode(texts)
        out.append({"threads": t, "texts": len(texts), "seconds": tm.seconds,
                    "texts_per_second": len(texts) / tm.seconds})
        log.info("  %s threads=%d: %.1fs (%.0f texts/s)", short_name(model_name), t, tm.seconds, len(texts) / tm.seconds)
    torch.set_num_threads(max_t)
    return out


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true", help="local smoke test with TF-IDF stand-in embedder")
    ap.add_argument("--no-cloud", action="store_true", help="do not download/upload from cloud storage (S3)")
    args = ap.parse_args()
    set_seed()

    if not PROCESSED_FILE.exists() and not args.no_cloud:
        blob.download(CONTAINER_PROCESSED, PROCESSED_FILE.name, PROCESSED_FILE)
    df = pd.read_parquet(PROCESSED_FILE)
    log.info("loaded %d processed pairs", len(df))

    val_w = build_workload(df, "validation", VAL_PAIRS, SEED)
    test_w = build_workload(df, "test", TEST_PAIRS, SEED)
    log.info("validation workload: %d requests, %d cache entries", len(val_w["query_texts"]), len(val_w["cache_texts"]))
    log.info("test workload: %d requests, %d cache entries (%.1f%% reusable)",
             len(test_w["query_texts"]), len(test_w["cache_texts"]), 100 * test_w["reusable"].mean())

    models = ["tfidf", "tfidf"] if args.smoke else MODELS
    labels = [short_name(BASELINE_MODEL), short_name(PROPOSED_MODEL)]
    result = {"smoke_test": args.smoke, "environment": environment_info(),
              "settings": {"val_pairs": len(val_w["query_texts"]), "test_pairs": len(test_w["query_texts"]),
                           "baseline_threshold": BASELINE_THRESHOLD, "target_false_hit_rate": TARGET_FALSE_HIT_RATE,
                           "threshold_grid": [THRESHOLD_GRID[0], THRESHOLD_GRID[-1], 0.01], "seed": SEED},
              "workload": {"test_cache_entries": len(test_w["cache_texts"]),
                           "test_reusable_share": float(test_w["reusable"].mean()),
                           "test_duplicate_label_share": float(test_w["pairs"]["label"].mean())},
              "models": {}}

    with Timer() as total:
        for model, label in zip(models, labels):
            log.info("=== model %s ===", label)
            emb = Embedder(model)
            if args.smoke:
                emb.fit(val_w["cache_texts"] + val_w["query_texts"] + test_w["cache_texts"] + test_w["query_texts"])
            sv = score_workload(emb, val_w)
            st = score_workload(emb, test_w)
            val_sweep, test_sweep = sweep(sv), sweep(st)
            tau_star = calibrate(val_sweep, TARGET_FALSE_HIT_RATE)
            fixed = metrics_at(st["sims"], st["correct"], st["reusable"], BASELINE_THRESHOLD)
            calib = metrics_at(st["sims"], st["correct"], st["reusable"], tau_star)
            log.info("  fixed tau=%.2f -> hit %.3f, false-hit %.3f", BASELINE_THRESHOLD, fixed["hit_rate"], fixed["false_hit_rate"])
            log.info("  calibrated tau*=%.2f -> hit %.3f, false-hit %.3f", tau_star, calib["hit_rate"], calib["false_hit_rate"])
            result["models"][label] = {
                "model_id": model,
                "calibrated_threshold": tau_star,
                "val_calibrated": next(m for m in val_sweep if m["threshold"] == tau_star),
                "test_fixed": fixed, "test_fixed_ci95": bootstrap_ci(st, BASELINE_THRESHOLD),
                "test_calibrated": calib, "test_calibrated_ci95": bootstrap_ci(st, tau_star),
                "val_sweep": val_sweep, "test_sweep": test_sweep,
                "embedding_seconds_test": st["embed_seconds"], "texts_embedded_test": st["n_texts"],
                "similarity_stats_test": {
                    "correct_mean": float(st["sims"][st["correct"]].mean()) if st["correct"].any() else None,
                    "incorrect_mean": float(st["sims"][~st["correct"]].mean()) if (~st["correct"]).any() else None},
                "epsilon_sensitivity": [
                    {"target_false_hit_rate": eps, "threshold": (t := calibrate(val_sweep, eps)),
                     **{k: v for k, v in metrics_at(st["sims"], st["correct"], st["reusable"], t).items() if k != "threshold"}}
                    for eps in (0.02, 0.05, 0.10, 0.15, 0.20)],
                "lookup_latency_fixed": lookup_latency(emb, test_w, BASELINE_THRESHOLD, LATENCY_QUERIES),
                "thread_scaling": thread_scaling(model, test_w["cache_texts"][:SCALING_TEXTS], args.smoke),
            }
    result["total_eval_seconds"] = total.seconds
    # Proposed = calibrated threshold + the embedding model with the higher VALIDATION hit rate
    # under the error budget (selection never looks at the test split).
    best = max(labels, key=lambda l: result["models"][l]["val_calibrated"]["hit_rate"])
    result["configs"] = {
        "baseline": {"model": labels[0], "threshold": BASELINE_THRESHOLD, "kind": "fixed"},
        "proposed": {"model": best, "threshold": result["models"][best]["calibrated_threshold"], "kind": "calibrated",
                     "selected_on": "validation hit rate under the false-hit budget"},
    }
    log.info("proposed configuration: %s", result["configs"]["proposed"])
    out = RESULTS_DIR / "eval_results.json"
    save_json(result, out)
    log.info("saved %s (total %.1fs)", out, total.seconds)
    if not args.no_cloud:
        blob.upload(out, CONTAINER_RESULTS, f"{result['environment']['timestamp_utc'][:10]}/eval_results.json")


if __name__ == "__main__":
    main()
