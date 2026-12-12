"""The semantic cache itself: an exact cosine-similarity FAISS index + stored answers."""
import time

import faiss
import numpy as np


class SemanticCache:
    """Stores (question, answer) pairs and returns a cached answer for a new
    question when the most similar cached question has cosine similarity >= threshold.

    Baseline  : one fixed, hand-picked threshold (GPTCache style, 0.80).
    Proposed  : threshold calibrated on a validation split so that the
                false-hit rate stays below a target error budget.
    """

    def __init__(self, embedder, threshold: float):
        self.embedder = embedder
        self.threshold = threshold
        self.index = None
        self.questions, self.answers = [], []

    def add(self, questions, answers=None, embeddings=None):
        questions = list(questions)
        answers = list(answers) if answers is not None else [None] * len(questions)
        emb = embeddings if embeddings is not None else self.embedder.encode(questions)
        if self.index is None:
            self.index = faiss.IndexFlatIP(emb.shape[1])  # inner product = cosine on unit vectors
        self.index.add(emb)
        self.questions += questions
        self.answers += answers

    def nearest(self, query_emb: np.ndarray):
        """Top-1 similarity and index for each query embedding."""
        if self.index is None or self.index.ntotal == 0:
            n = len(query_emb)
            return np.full(n, -1.0, dtype=np.float32), np.full(n, -1, dtype=np.int64)
        sims, idx = self.index.search(query_emb, 1)
        return sims[:, 0], idx[:, 0]

    def lookup(self, question: str):
        """Full online path for one request. Returns (hit, answer, similarity, matched_question, ms)."""
        t0 = time.perf_counter()
        q = self.embedder.encode([question])
        sim, idx = self.nearest(q)
        hit = bool(idx[0] >= 0 and sim[0] >= self.threshold)
        ms = (time.perf_counter() - t0) * 1000
        if hit:
            return True, self.answers[idx[0]], float(sim[0]), self.questions[idx[0]], ms
        return False, None, float(sim[0]), (self.questions[idx[0]] if idx[0] >= 0 else None), ms
