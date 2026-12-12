"""Embedding back-ends.

* "st:<model>"  - a sentence-transformers model (used for all real experiments)
* "tfidf"       - character TF-IDF + SVD; ONLY for offline smoke tests when the
                  model hub is unreachable. Results from it are never reported.
"""
import numpy as np

from config import EMBED_BATCH, SEED

_cache = {}


class Embedder:
    def __init__(self, name: str, threads: int | None = None):
        self.name = name
        self.backend = "tfidf" if name == "tfidf" else "st"
        if threads:
            import torch
            torch.set_num_threads(threads)
        if self.backend == "st":
            from sentence_transformers import SentenceTransformer
            if name not in _cache:
                _cache[name] = SentenceTransformer(name, device="cpu")
            self.model = _cache[name]
        else:
            self.model = None

    def fit(self, texts):  # only needed for the tfidf smoke-test backend
        if self.backend == "tfidf":
            from sklearn.decomposition import TruncatedSVD
            from sklearn.feature_extraction.text import TfidfVectorizer
            self.vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), min_df=1)
            X = self.vec.fit_transform(texts)
            self.svd = TruncatedSVD(n_components=min(128, X.shape[1] - 1), random_state=SEED).fit(X)
        return self

    def encode(self, texts, batch_size: int = EMBED_BATCH) -> np.ndarray:
        texts = list(texts)
        if self.backend == "st":
            e = self.model.encode(texts, batch_size=batch_size, convert_to_numpy=True,
                                  normalize_embeddings=True, show_progress_bar=False)
        else:
            e = self.svd.transform(self.vec.transform(texts))
            e = e / np.maximum(np.linalg.norm(e, axis=1, keepdims=True), 1e-12)
        return np.ascontiguousarray(e, dtype=np.float32)


def short_name(model: str) -> str:
    return model.split("/")[-1]
