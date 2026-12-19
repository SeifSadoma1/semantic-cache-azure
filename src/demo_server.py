"""Live demo: a small web app that answers questions through the semantic cache.

On AWS it runs on every EC2 instance of the Auto Scaling group, behind the
Application Load Balancer (port 8000, health check GET /health). Each request is
counted in CloudWatch (namespace SemCache): CacheHit, CacheMiss, LookupLatencyMs.

    uvicorn demo_server:app --app-dir src --host 0.0.0.0 --port 8000
"""
import html
import os
import threading
import time

from fastapi import FastAPI, Form
from fastapi.responses import HTMLResponse

from cache import SemanticCache
from config import MODELS, RESULTS_DIR
from embeddings import Embedder, short_name
from llm import GeminiLLM
from utils import aws_ec2_metadata, cloud_label, get_logger, load_json

log = get_logger("demo")
store = load_json(RESULTS_DIR / "cache_store.json")
SMOKE = store["model"] == "tfidf"  # cache_store from a local smoke test
model_id = store["model"] if (SMOKE or "/" in store["model"]) else next(m for m in MODELS if short_name(m) == store["model"])
embedder = Embedder(model_id)
if SMOKE:
    embedder.fit(store["questions"])
cache = SemanticCache(embedder, threshold=store["threshold"])
cache.add(store["questions"], store["answers"])
try:
    llm = GeminiLLM(dry_run=SMOKE)
except RuntimeError as e:  # no key yet: serve cache hits, report misses, keep /health up
    log.warning("LLM disabled: %s", e)
    llm = None
vm_label = cloud_label()
ec2 = aws_ec2_metadata()
stats = {"requests": 0, "hits": 0}

# ---- CloudWatch custom metrics, sent in the background every 30 s (never slows a request)
_pending = []
_lock = threading.Lock()


def _metric(name, value, unit="Count"):
    with _lock:
        _pending.append({"MetricName": name, "Value": float(value), "Unit": unit})


def _flush_loop():
    if not ec2:
        return
    try:
        import boto3
        cw = boto3.client("cloudwatch", region_name=ec2.get("region", os.getenv("AWS_REGION", "us-east-1")))
    except Exception as e:  # boto3 missing or no role: the demo still works
        log.warning("CloudWatch metrics disabled: %s", e)
        return
    while True:
        time.sleep(30)
        with _lock:
            batch, _pending[:] = _pending[:], []
        for i in range(0, len(batch), 500):
            try:
                cw.put_metric_data(Namespace="SemCache", MetricData=batch[i:i + 500])
            except Exception as e:
                log.warning("put_metric_data failed: %s", e)


threading.Thread(target=_flush_loop, daemon=True).start()
app = FastAPI(title="Semantic Cache Demo")

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Semantic Cache Demo</title>
<style>body{{font-family:system-ui,sans-serif;max-width:760px;margin:40px auto;padding:0 16px;color:#222}}
input[type=text]{{width:100%;padding:10px;font-size:16px}}button{{padding:10px 18px;font-size:16px;margin-top:8px}}
.box{{border:1px solid #ddd;border-radius:8px;padding:14px;margin-top:18px}}.hit{{color:#1a7f37;font-weight:700}}
.miss{{color:#b35900;font-weight:700}}small{{color:#666}}</style></head><body>
<h2>Semantic Cache for a Cloud-Hosted LLM</h2>
<small>Served by {vm} · embedding model {model} · threshold {tau:.2f} · cache size {size} ·
requests {req} · hits {hits}</small>
<form method="post" action="/ask"><input type="text" name="q" placeholder="Ask a question..." value="{q}" autofocus>
<br><button type="submit">Ask</button></form>{result}</body></html>"""


def render(q="", result=""):
    who = vm_label + (f" ({ec2['instance_id']})" if ec2 else "")
    return PAGE.format(vm=html.escape(who),
                       model=short_name(model_id), tau=cache.threshold, size=len(cache.questions),
                       req=stats["requests"], hits=stats["hits"], q=html.escape(q), result=result)


@app.get("/", response_class=HTMLResponse)
def index():
    return render()


@app.post("/ask", response_class=HTMLResponse)
def ask(q: str = Form(...)):
    stats["requests"] += 1
    hit, ans, sim, matched, ms = cache.lookup(q)
    _metric("CacheHit" if hit else "CacheMiss", 1)
    _metric("LookupLatencyMs", ms, "Milliseconds")
    log.info("ask hit=%s sim=%.3f lookup_ms=%.1f", hit, sim, ms)
    if hit:
        stats["hits"] += 1
        res = (f'<div class="box"><span class="hit">CACHE HIT</span> · similarity {sim:.3f} · {ms:.0f} ms<br>'
               f'<small>matched: {html.escape(matched)}</small><p>{html.escape(ans)}</p></div>')
    elif llm is None:
        res = f'<div class="box"><span class="miss">CACHE MISS</span> · best similarity {sim:.3f} · LLM not configured on this instance</div>'
    else:
        r = llm.ask(q)
        cache.add([q], [r["answer"]])
        res = (f'<div class="box"><span class="miss">CACHE MISS → Gemini</span> · best similarity {sim:.3f} · '
               f'{ms + r["latency_ms"]:.0f} ms ({r["input_tokens"]}+{r["output_tokens"]} tokens)'
               f'<p>{html.escape(r["answer"])}</p></div>')
    return render(q, res)


@app.get("/health")
def health():
    return {"status": "ok", "served_by": vm_label, "instance": ec2.get("instance_id"), "cache_size": len(cache.questions)}


@app.post("/api/lookup")
def api_lookup(q: str = Form(...)):
    """Cache lookup only (embedding + FAISS search), never calls the LLM. Used by the load test."""
    hit, ans, sim, matched, ms = cache.lookup(q)
    _metric("CacheHit" if hit else "CacheMiss", 1)
    _metric("LookupLatencyMs", ms, "Milliseconds")
    return {"hit": hit, "similarity": sim, "matched": matched, "latency_ms": ms,
            "instance": ec2.get("instance_id"), "az": ec2.get("availability_zone")}


@app.post("/api/ask")
def api_ask(q: str = Form(...)):
    hit, ans, sim, matched, ms = cache.lookup(q)
    _metric("CacheHit" if hit else "CacheMiss", 1)
    _metric("LookupLatencyMs", ms, "Milliseconds")
    if hit:
        return {"source": "cache", "answer": ans, "similarity": sim, "matched": matched, "latency_ms": ms}
    if llm is None:
        return {"source": "none", "answer": None, "similarity": sim, "latency_ms": ms, "error": "LLM not configured"}
    r = llm.ask(q)
    cache.add([q], [r["answer"]])
    return {"source": "llm", "answer": r["answer"], "similarity": sim, "latency_ms": ms + r["latency_ms"]}
