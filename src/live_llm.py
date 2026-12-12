"""Step 3: live end-to-end run against the real cloud-hosted LLM.

Replays a small request stream through the PROPOSED cache on the Azure VM:
  phase A - the first question of each sampled pair is asked (cache is empty
            for it -> real Gemini call) and the answer is stored in the cache;
  phase B - the second question of each pair is asked; the cache either
            answers it (hit) or forwards it to Gemini (miss).
Real latencies and token counts are recorded. The mean LLM latency and tokens
per call are then used by make_report.py to compute latency and cost for the
full test workload.

Usage:
    python src/live_llm.py                 # real run (needs GEMINI_API_KEY)
    python src/live_llm.py --dry-run --no-cloud   # local smoke test only
"""
import argparse

import numpy as np
import pandas as pd

import cloud_storage as blob
from cache import SemanticCache
from config import (CONTAINER_RESULTS, GEMINI_MODEL, LIVE_PAIRS, MODELS, PROCESSED_FILE,
                    RESULTS_DIR, SEED)
from embeddings import Embedder, short_name
from llm import GeminiLLM, price_per_call
from utils import environment_info, get_logger, load_json, save_json, set_seed

log = get_logger("live")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="fake LLM (smoke test only)")
    ap.add_argument("--no-cloud", action="store_true")
    ap.add_argument("--smoke", action="store_true", help="use TF-IDF stand-in embedder")
    args = ap.parse_args()
    set_seed()

    ev = load_json(RESULTS_DIR / "eval_results.json")
    prop = ev["configs"]["proposed"]
    model_id = "tfidf" if args.smoke else next(m for m in MODELS if short_name(m) == prop["model"])
    tau = prop["threshold"]

    df = pd.read_parquet(PROCESSED_FILE)
    pairs = df[df["split"] == "test"].sample(n=LIVE_PAIRS, random_state=SEED + 1).reset_index(drop=True)

    emb = Embedder(model_id)
    if args.smoke:
        emb.fit(pairs["question1"].tolist() + pairs["question2"].tolist())
    cache = SemanticCache(emb, threshold=tau)
    llm = GeminiLLM(dry_run=args.dry_run)
    log.info("live run: %d pairs, model=%s, tau=%.2f, llm=%s", len(pairs), prop["model"], tau, GEMINI_MODEL)

    records, cids = [], []  # cids[j] = duplicate-cluster id of cached entry j
    for phase, col, cid_col in (("A", "question1", "cid1"), ("B", "question2", "cid2")):
        for i, row in pairs.iterrows():
            q = row[col]
            hit, ans, sim, matched, lookup_ms = cache.lookup(q)
            rec = {"phase": phase, "pair": int(i), "question": q, "label": int(row["label"]),
                   "cache_hit": hit, "similarity": sim, "matched_question": matched,
                   "lookup_ms": lookup_ms}
            if hit:
                j = cache.questions.index(matched)
                rec.update({"llm_ms": 0.0, "input_tokens": 0, "output_tokens": 0,
                            "total_ms": lookup_ms, "answer": ans,
                            "hit_correct": bool(cids[j] == row[cid_col])})
            else:
                r = llm.ask(q)
                cache.add([q], [r["answer"]])
                cids.append(row[cid_col])
                rec.update({"llm_ms": r["latency_ms"], "input_tokens": r["input_tokens"],
                            "output_tokens": r["output_tokens"], "total_ms": lookup_ms + r["latency_ms"],
                            "answer": r["answer"], "hit_correct": None})
            records.append(rec)
            log.info("%s%02d %s sim=%.3f total=%.0fms", phase, i, "HIT " if hit else "MISS", sim, rec["total_ms"])

    rec = pd.DataFrame(records)
    misses = rec[~rec["cache_hit"]]
    hits = rec[rec["cache_hit"]]
    mean_in, mean_out = float(misses["input_tokens"].mean()), float(misses["output_tokens"].mean())
    summary = {
        "dry_run": args.dry_run, "smoke_test": args.smoke,
        "environment": environment_info(),
        "llm_model": GEMINI_MODEL, "embedding_model": prop["model"], "threshold": tau,
        "requests": len(rec), "llm_calls": len(misses), "cache_hits": len(hits),
        "phase_b_hit_rate": float(rec[rec.phase == "B"]["cache_hit"].mean()),
        "mean_llm_latency_ms": float(misses["llm_ms"].mean()),
        "p95_llm_latency_ms": float(np.percentile(misses["llm_ms"], 95)),
        "mean_hit_latency_ms": float(hits["total_ms"].mean()) if len(hits) else None,
        "hits_correct": int(hits["hit_correct"].sum()) if len(hits) else 0,
        "mean_miss_latency_ms": float(misses["total_ms"].mean()),
        "mean_input_tokens": mean_in, "mean_output_tokens": mean_out,
        "estimated_price_per_llm_call_usd": price_per_call(GEMINI_MODEL, mean_in, mean_out),
        "actual_cost_usd": 0.0,  # Gemini API free tier
    }
    rec.to_csv(RESULTS_DIR / "live_requests.csv", index=False)
    save_json(summary, RESULTS_DIR / "live_results.json")
    save_json({"model": model_id, "threshold": tau, "questions": cache.questions, "answers": cache.answers},
              RESULTS_DIR / "cache_store.json")
    log.info("live summary: %s", {k: v for k, v in summary.items() if k != "environment"})
    if not args.no_cloud:
        day = summary["environment"]["timestamp_utc"][:10]
        for f in ("live_results.json", "live_requests.csv", "cache_store.json"):
            blob.upload(RESULTS_DIR / f, CONTAINER_RESULTS, f"{day}/{f}")


if __name__ == "__main__":
    main()
