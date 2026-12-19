"""Step 4: turn the raw results into the tables and figures used in the report.

Reads results/eval_results.json and results/live_results.json and writes:
  results/summary.json, results/table_results.csv, results/summary.md
  results/fig_threshold_sweep.png, fig_baseline_vs_proposed.png,
  results/fig_live_latency.png, fig_thread_scaling.png
"""
import argparse

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

import cloud_storage as blob
from config import CONTAINER_RESULTS, RESULTS_DIR, TARGET_FALSE_HIT_RATE, TEST_PAIRS
from llm import price_per_call
from utils import cloud_label, get_logger, load_json, save_json

log = get_logger("report")
C_BASE, C_PROP, C_GREY = "#4C72B0", "#DD8452", "#8C8C8C"
plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False,
                     "figure.dpi": 150, "savefig.bbox": "tight"})


def row(name, m, lookup_ms, llm_ms, call_price, n_req):
    hr = m["hit_rate"] if m else 0.0
    lat = (lookup_ms if m else 0.0) + (1 - hr) * llm_ms
    return {"approach": name,
            "hit_rate": hr,
            "correct_hit_rate": m["correct_hit_rate"] if m else 0.0,
            "false_hit_rate": m["false_hit_rate"] if m else 0.0,
            "wrong_answer_rate": m["wrong_answer_rate"] if m else 0.0,
            "reuse_recall": m["reuse_recall"] if m else 0.0,
            "llm_calls_per_1k": 1000 * (1 - hr),
            "mean_latency_ms": lat,
            "workload_time_s": n_req * lat / 1000,
            "cost_per_1k_usd": 1000 * (1 - hr) * call_price}


def pct(new, old):
    return 100 * (new - old) / old if old else float("nan")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-cloud", action="store_true")
    args = ap.parse_args()

    ev = load_json(RESULTS_DIR / "eval_results.json")
    live = load_json(RESULTS_DIR / "live_results.json")
    flag = " [SMOKE TEST - NOT REAL RESULTS]" if ev.get("smoke_test") or live.get("dry_run") else ""
    base_cfg, prop_cfg = ev["configs"]["baseline"], ev["configs"]["proposed"]
    mb, mp = ev["models"][base_cfg["model"]], ev["models"][prop_cfg["model"]]
    other = next((l for l in ev["models"] if l != base_cfg["model"]), base_cfg["model"])
    mo = ev["models"][other]
    n_req = ev["settings"]["test_pairs"]
    llm_ms = live["mean_llm_latency_ms"]
    call_price = price_per_call(live["llm_model"], live["mean_input_tokens"], live["mean_output_tokens"])

    rows = [
        row("No cache (every request goes to the LLM)", None, 0, llm_ms, call_price, n_req),
        row(f"Baseline: {base_cfg['model']}, fixed t={base_cfg['threshold']:.2f}", mb["test_fixed"],
            mb["lookup_latency_fixed"]["mean_ms"], llm_ms, call_price, n_req),
        row(f"Ablation: {other}, fixed t={ev['settings']['baseline_threshold']:.2f}", mo["test_fixed"],
            mo["lookup_latency_fixed"]["mean_ms"], llm_ms, call_price, n_req),
        row(f"Ablation: {base_cfg['model']}, calibrated t={mb['calibrated_threshold']:.2f}", mb["test_calibrated"],
            mb["lookup_latency_fixed"]["mean_ms"], llm_ms, call_price, n_req),
        row(f"Ablation: {other}, calibrated t={mo['calibrated_threshold']:.2f}", mo["test_calibrated"],
            mo["lookup_latency_fixed"]["mean_ms"], llm_ms, call_price, n_req),
        row(f"Proposed: {prop_cfg['model']}, calibrated t={prop_cfg['threshold']:.2f}", mp["test_calibrated"],
            mp["lookup_latency_fixed"]["mean_ms"], llm_ms, call_price, n_req),
    ]
    b, p = rows[1], rows[-1]
    pd.DataFrame(rows).to_csv(RESULTS_DIR / "table_results.csv", index=False)
    improvement = {k: pct(p[k], b[k]) for k in ("hit_rate", "correct_hit_rate", "false_hit_rate", "wrong_answer_rate",
                                                 "mean_latency_ms", "workload_time_s", "cost_per_1k_usd")}
    summary = {"flag": flag.strip(), "rows": rows, "improvement_proposed_vs_baseline_pct": improvement,
               "llm_model": live["llm_model"], "mean_llm_latency_ms": llm_ms,
               "estimated_price_per_llm_call_usd": call_price, "test_requests": n_req,
               "ci95": {"baseline": mb["test_fixed_ci95"], "proposed": mp["test_calibrated_ci95"]}}
    save_json(summary, RESULTS_DIR / "summary.json")

    lines = [f"# Results summary{flag}", "",
             f"Test workload: {n_req} requests. LLM: {live['llm_model']} (mean latency {llm_ms:.0f} ms, "
             f"estimated paid-tier price ${call_price:.6f}/call; actual cost $0, free tier).", "",
             "| Approach | Hit rate | Correct-hit rate | False-hit rate | Wrong answers (all req.) | Mean latency (ms) | Time for workload (s) | Cost / 1k req ($) |",
             "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['approach']} | {r['hit_rate']:.3f} | {r['correct_hit_rate']:.3f} | {r['false_hit_rate']:.3f} | {r['wrong_answer_rate']:.3f} | "
                     f"{r['mean_latency_ms']:.0f} | {r['workload_time_s']:.0f} | {r['cost_per_1k_usd']:.4f} |")
    lines += ["", "Proposed vs baseline (relative change, %): " +
              ", ".join(f"{k} {v:+.1f}%" for k, v in improvement.items())]
    lines += ["", "## Error-budget sensitivity (calibrated on validation, measured on test)", "",
              "| Model | Target false-hit rate | Threshold | Hit rate | Correct-hit rate | False-hit rate |", "|---|---|---|---|---|---|"]
    for lab, m in ((base_cfg["model"], mb), (other, mo)):
        for e in m["epsilon_sensitivity"]:
            lines.append(f"| {lab} | {e['target_false_hit_rate']:.2f} | {e['threshold']:.2f} | {e['hit_rate']:.3f} | "
                         f"{e['correct_hit_rate']:.3f} | {e['false_hit_rate']:.3f} |")
    (RESULTS_DIR / "summary.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))

    # ---------- Fig: threshold sweep
    fig, ax = plt.subplots(1, 2, figsize=(10, 3.6))
    for lab, m, c in ((base_cfg["model"], mb, C_BASE), (other, mo, C_PROP)):
        s = pd.DataFrame(m["test_sweep"])
        ax[0].plot(s.threshold, s.hit_rate, color=c, label=lab)
        ax[1].plot(s.threshold, s.false_hit_rate, color=c, label=lab)
    ax[1].axhline(TARGET_FALSE_HIT_RATE, color=C_GREY, ls="--", lw=1, label=f"target {TARGET_FALSE_HIT_RATE:.0%}")
    for a, key in ((ax[0], "hit_rate"), (ax[1], "false_hit_rate")):
        a.scatter([b_t := base_cfg["threshold"]], [mb["test_fixed"][key]], color=C_BASE, marker="o", zorder=3, s=40)
        a.scatter([prop_cfg["threshold"]], [mp["test_calibrated"][key]], color=C_PROP, marker="*", zorder=3, s=110)
        a.set_xlabel("Similarity threshold")
    ax[0].set_ylabel("Cache hit rate"); ax[1].set_ylabel("False-hit rate (wrong / served hits)")
    ax[0].set_title("Hit rate vs. threshold"); ax[1].set_title("False-hit rate vs. threshold")
    ax[1].legend(frameon=False, fontsize=8)
    fig.suptitle(f"Test split, {n_req} requests (o = baseline, * = proposed){flag}", fontsize=10)
    fig.savefig(RESULTS_DIR / "fig_threshold_sweep.png"); plt.close(fig)

    # ---------- Fig: baseline vs proposed
    fig, ax = plt.subplots(1, 3, figsize=(10, 3.2))
    names = ["Baseline", "Proposed"]
    for a, key, title in ((ax[0], "hit_rate", "Hit rate"), (ax[1], "false_hit_rate", "False-hit rate"),
                          (ax[2], "cost_per_1k_usd", "Est. cost per 1k requests ($)")):
        vals = [b[key], p[key]]
        bars = a.bar(names, vals, color=[C_BASE, C_PROP], width=0.55)
        a.bar_label(bars, fmt="%.3f" if key != "cost_per_1k_usd" else "%.4f", fontsize=8)
        a.set_title(title, fontsize=10)
    fig.suptitle(f"Baseline vs. proposed on the test split{flag}", fontsize=10)
    fig.savefig(RESULTS_DIR / "fig_baseline_vs_proposed.png"); plt.close(fig)

    # ---------- Fig: live latency
    rec = pd.read_csv(RESULTS_DIR / "live_requests.csv")
    fig, ax = plt.subplots(figsize=(5, 3.4))
    groups = [rec[rec.cache_hit]["total_ms"], rec[~rec.cache_hit]["total_ms"]]
    ax.boxplot(groups, tick_labels=[f"Cache hit (n={len(groups[0])})", f"Cache miss -> LLM (n={len(groups[1])})"],
               showfliers=True)
    ax.set_yscale("log"); ax.set_ylabel("End-to-end latency (ms, log scale)")
    ax.set_title(f"Live requests on {cloud_label()}{flag}", fontsize=10)
    fig.savefig(RESULTS_DIR / "fig_live_latency.png"); plt.close(fig)

    # ---------- Fig: thread scaling
    if mb["thread_scaling"]:
        fig, ax = plt.subplots(figsize=(5, 3.4))
        for lab, m, c in ((base_cfg["model"], mb, C_BASE), (other, mo, C_PROP)):
            s = pd.DataFrame(m["thread_scaling"])
            ax.plot(s.threads, s.texts_per_second, marker="o", color=c, label=lab)
        ax.set_xlabel("CPU threads on the VM"); ax.set_ylabel("Embedding throughput (texts/s)")
        ax.set_xticks(pd.DataFrame(mb["thread_scaling"]).threads)
        ax.legend(frameon=False, fontsize=8); ax.set_title("Embedding throughput vs. threads", fontsize=10)
        fig.savefig(RESULTS_DIR / "fig_thread_scaling.png"); plt.close(fig)

    if not args.no_cloud:
        day = ev["environment"]["timestamp_utc"][:10]
        blob.upload_dir(RESULTS_DIR, CONTAINER_RESULTS, day)
    log.info("report files written to %s", RESULTS_DIR)


if __name__ == "__main__":
    main()
