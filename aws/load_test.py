"""Load test for the Auto Scaling group. Run in AWS CloudShell:

    python3 aws/load_test.py http://<DemoUrl> --minutes 10 --workers 48

It calls POST /api/lookup (embedding + FAISS search, no LLM call, so the Gemini
free tier is not touched) as fast as it can, prints which instance and AZ answered,
and writes load_test_results.json. Watch the "Web ASG" widget on the CloudWatch
dashboard: average CPU goes above the 50 % target and the group scales out.
"""
import argparse
import collections
import json
import random
import statistics
import threading
import time
import urllib.parse
import urllib.request

TOPICS = ["learn python", "lose weight", "improve my english", "start a business", "get a job at google",
          "become a data scientist", "invest in stocks", "stop procrastinating", "make money online",
          "prepare for an interview", "learn machine learning", "travel cheaply", "sleep better", "write a novel"]
FORMS = ["How can I {}?", "What is the best way to {}?", "How do I {} fast?", "Any tips to {}?", "What should I do to {}?"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--minutes", type=float, default=10)
    ap.add_argument("--workers", type=int, default=48)
    a = ap.parse_args()
    end = time.time() + a.minutes * 60
    lat, errors, by_inst, per_min = [], [0], collections.Counter(), collections.Counter()
    lock = threading.Lock()

    def worker():
        while time.time() < end:
            q = random.choice(FORMS).format(random.choice(TOPICS)) + f" ({random.randint(1, 10**6)})"
            data = urllib.parse.urlencode({"q": q}).encode()
            t0 = time.perf_counter()
            try:
                with urllib.request.urlopen(a.url.rstrip("/") + "/api/lookup", data=data, timeout=30) as r:
                    body = json.load(r)
                ms = (time.perf_counter() - t0) * 1000
                with lock:
                    lat.append(ms)
                    by_inst[f"{body.get('instance')} ({body.get('az')})"] += 1
                    per_min[int((time.time() - start) // 60)] += 1
            except Exception:
                with lock:
                    errors[0] += 1

    start = time.time()
    threads = [threading.Thread(target=worker, daemon=True) for _ in range(a.workers)]
    for t in threads:
        t.start()
    while any(t.is_alive() for t in threads):
        time.sleep(30)
        with lock:
            print(f"{(time.time() - start) / 60:4.1f} min  requests={len(lat)}  errors={errors[0]}  instances={dict(by_inst)}", flush=True)
    lat.sort()
    res = {"url": a.url, "minutes": a.minutes, "workers": a.workers, "requests": len(lat), "errors": errors[0],
           "req_per_s": len(lat) / (a.minutes * 60), "p50_ms": statistics.median(lat) if lat else None,
           "p95_ms": lat[int(0.95 * len(lat))] if lat else None, "by_instance": dict(by_inst),
           "requests_per_minute": [per_min[i] for i in sorted(per_min)]}
    json.dump(res, open("load_test_results.json", "w"), indent=2)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
