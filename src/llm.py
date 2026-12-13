"""Client for the cloud-hosted LLM (Google Gemini API, free tier).

Every call returns the answer plus the measured latency and token usage, which
are needed for the latency and cost analysis.
"""
import time

from config import (GEMINI_API_KEY, GEMINI_FALLBACKS, GEMINI_MODEL, LLM_MAX_OUTPUT_TOKENS, LLM_MIN_INTERVAL_S,
                    PRICES_PER_1M, SYSTEM_PROMPT)
from utils import get_logger

log = get_logger("llm")


class GeminiLLM:
    def __init__(self, model: str = GEMINI_MODEL, dry_run: bool = False):
        self.model = model
        self.dry_run = dry_run
        self._last = 0.0
        self.tried = set()
        if not dry_run:
            if not GEMINI_API_KEY:
                raise RuntimeError("GEMINI_API_KEY is not set (put it in .env).")
            from google import genai
            self.client = genai.Client(api_key=GEMINI_API_KEY)

    def _throttle(self):
        wait = LLM_MIN_INTERVAL_S - (time.time() - self._last)
        if wait > 0 and not self.dry_run:
            time.sleep(wait)
        self._last = time.time()

    def ask(self, question: str) -> dict:
        if self.dry_run:  # used only by the local smoke test; never reported
            return {"answer": f"[dry-run answer to: {question}]", "latency_ms": 0.0,
                    "input_tokens": 0, "output_tokens": 0, "dry_run": True}
        from google.genai import types
        cfg = types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT,
                                          max_output_tokens=LLM_MAX_OUTPUT_TOKENS, temperature=0.2)
        for attempt in range(12):
            self._throttle()
            t0 = time.perf_counter()
            try:
                r = self.client.models.generate_content(model=self.model, contents=question, config=cfg)
            except Exception as e:  # rate limit / transient errors -> back off and retry
                msg = str(e)
                if "404" in msg or "NOT_FOUND" in msg:  # model not offered to this key: switch model
                    left = [m for m in GEMINI_FALLBACKS if m != self.model and m not in self.tried]
                    self.tried.add(self.model)
                    if not left:
                        raise
                    log.warning("model %s not available (%s); switching to %s", self.model, msg[:80], left[0])
                    self.model = left[0]
                    continue
                delay = 10 * (attempt + 1)
                log.warning("LLM call failed (%s); retrying in %ds", str(e)[:120], delay)
                time.sleep(delay)
                continue
            ms = (time.perf_counter() - t0) * 1000
            u = r.usage_metadata
            out_tok = (getattr(u, "candidates_token_count", 0) or 0) + (getattr(u, "thoughts_token_count", 0) or 0)
            return {"answer": (r.text or "").strip(), "latency_ms": ms, "model": self.model,
                    "input_tokens": getattr(u, "prompt_token_count", 0) or 0,
                    "output_tokens": out_tok, "dry_run": False}
        raise RuntimeError("LLM call failed after retries")


def price_per_call(model: str, input_tokens: float, output_tokens: float) -> float:
    p_in, p_out = PRICES_PER_1M.get(model, PRICES_PER_1M["gemini-2.5-flash-lite"])
    return (input_tokens * p_in + output_tokens * p_out) / 1e6
