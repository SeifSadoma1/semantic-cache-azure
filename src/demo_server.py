"""Live demo: a small web app on the Azure VM that answers questions through the semantic cache.

Run on the VM:
    uvicorn demo_server:app --app-dir src --host 127.0.0.1 --port 8000
Then on your laptop open an SSH tunnel:
    ssh -L 8000:localhost:8000 azureuser@<VM_PUBLIC_IP>
and browse to http://localhost:8000
"""
import html

from fastapi import FastAPI, Form
from fastapi.responses import HTMLResponse

from cache import SemanticCache
from config import MODELS, RESULTS_DIR
from embeddings import Embedder, short_name
from llm import GeminiLLM
from utils import azure_vm_metadata, load_json

store = load_json(RESULTS_DIR / "cache_store.json")
SMOKE = store["model"] == "tfidf"  # cache_store from a local smoke test
model_id = store["model"] if (SMOKE or "/" in store["model"]) else next(m for m in MODELS if short_name(m) == store["model"])
embedder = Embedder(model_id)
if SMOKE:
    embedder.fit(store["questions"])
cache = SemanticCache(embedder, threshold=store["threshold"])
cache.add(store["questions"], store["answers"])
llm = GeminiLLM(dry_run=SMOKE)
vm = azure_vm_metadata()
stats = {"requests": 0, "hits": 0}
app = FastAPI(title="Semantic Cache Demo")

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Semantic Cache Demo</title>
<style>body{{font-family:system-ui,sans-serif;max-width:760px;margin:40px auto;padding:0 16px;color:#222}}
input[type=text]{{width:100%;padding:10px;font-size:16px}}button{{padding:10px 18px;font-size:16px;margin-top:8px}}
.box{{border:1px solid #ddd;border-radius:8px;padding:14px;margin-top:18px}}.hit{{color:#1a7f37;font-weight:700}}
.miss{{color:#b35900;font-weight:700}}small{{color:#666}}</style></head><body>
<h2>Semantic Cache for a Cloud-Hosted LLM</h2>
<small>Running on Azure VM {vm} · embedding model {model} · threshold {tau:.2f} · cache size {size} ·
requests {req} · hits {hits}</small>
<form method="post" action="/ask"><input type="text" name="q" placeholder="Ask a question..." value="{q}" autofocus>
<br><button type="submit">Ask</button></form>{result}</body></html>"""


def render(q="", result=""):
    return PAGE.format(vm=html.escape(f"{vm.get('vmSize', 'local')} / {vm.get('location', '-')}"),
                       model=short_name(model_id), tau=cache.threshold, size=len(cache.questions),
                       req=stats["requests"], hits=stats["hits"], q=html.escape(q), result=result)


@app.get("/", response_class=HTMLResponse)
def index():
    return render()


@app.post("/ask", response_class=HTMLResponse)
def ask(q: str = Form(...)):
    stats["requests"] += 1
    hit, ans, sim, matched, ms = cache.lookup(q)
    if hit:
        stats["hits"] += 1
        res = (f'<div class="box"><span class="hit">CACHE HIT</span> · similarity {sim:.3f} · {ms:.0f} ms<br>'
               f'<small>matched: {html.escape(matched)}</small><p>{html.escape(ans)}</p></div>')
    else:
        r = llm.ask(q)
        cache.add([q], [r["answer"]])
        res = (f'<div class="box"><span class="miss">CACHE MISS → Gemini</span> · best similarity {sim:.3f} · '
               f'{ms + r["latency_ms"]:.0f} ms ({r["input_tokens"]}+{r["output_tokens"]} tokens)'
               f'<p>{html.escape(r["answer"])}</p></div>')
    return render(q, res)


@app.post("/api/ask")
def api_ask(q: str = Form(...)):
    hit, ans, sim, matched, ms = cache.lookup(q)
    if hit:
        return {"source": "cache", "answer": ans, "similarity": sim, "matched": matched, "latency_ms": ms}
    r = llm.ask(q)
    cache.add([q], [r["answer"]])
    return {"source": "llm", "answer": r["answer"], "similarity": sim, "latency_ms": ms + r["latency_ms"]}
