"""Central configuration for the semantic-cache experiments.

Every number that affects the results lives here so the experiments are
reproducible. Values can be overridden with environment variables where noted.
"""
import os
from pathlib import Path

try:  # load .env if python-dotenv is installed
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
RESULTS_DIR = ROOT / "results"
DATA_DIR.mkdir(exist_ok=True)
RESULTS_DIR.mkdir(exist_ok=True)

SEED = 42

# ---------------------------------------------------------------- data
HF_DATASET = ("nyu-mll/glue", "qqp")          # Quora Question Pairs (GLUE version)
SPLIT_RATIOS = (0.70, 0.15, 0.15)            # train / validation / test
RAW_FILE = DATA_DIR / "qqp_raw.parquet"
PROCESSED_FILE = DATA_DIR / "qqp_processed.parquet"
PREP_STATS_FILE = RESULTS_DIR / "preprocessing_stats.json"

# ---------------------------------------------------------------- cloud storage
# aws  : Amazon S3 through the EC2 instance profile (no keys anywhere)
# azure: Azure Blob Storage (the first prototype)
CLOUD = os.getenv("CLOUD", "aws").lower()
S3_BUCKET = os.getenv("S3_BUCKET", "")
AWS_REGION = os.getenv("AWS_REGION", os.getenv("AWS_DEFAULT_REGION", "us-east-1"))
AZURE_CONN_STR = os.getenv("AZURE_STORAGE_CONNECTION_STRING", "")
CONTAINER_RAW = "qqp-raw"
CONTAINER_PROCESSED = "qqp-processed"
CONTAINER_RESULTS = "experiment-results"

# ---------------------------------------------------------------- embedding models
BASELINE_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
PROPOSED_MODEL = "BAAI/bge-small-en-v1.5"
MODELS = [BASELINE_MODEL, PROPOSED_MODEL]
EMBED_BATCH = 64

# ---------------------------------------------------------------- cache evaluation
VAL_PAIRS = int(os.getenv("VAL_PAIRS", 10000))    # pairs sampled from validation split (calibration)
TEST_PAIRS = int(os.getenv("TEST_PAIRS", 10000))  # pairs sampled from test split (reporting)
BASELINE_THRESHOLD = 0.80                         # GPTCache-style fixed similarity threshold
TARGET_FALSE_HIT_RATE = 0.05                      # error budget for the calibrated threshold
THRESHOLD_GRID = [round(0.50 + 0.01 * i, 2) for i in range(50)]  # 0.50 ... 0.99
LATENCY_QUERIES = 500                             # single-query lookups timed per model
SCALING_TEXTS = 4000                              # texts embedded per thread setting

# ---------------------------------------------------------------- LLM (Google Gemini API, free tier)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")
# tried in order if a model is not available to this API key (404)
GEMINI_FALLBACKS = ["gemini-3.1-flash-lite", "gemini-3-flash-preview", "gemini-2.5-flash", "gemini-flash-lite-latest", "gemini-flash-latest"]
LLM_MAX_OUTPUT_TOKENS = 256
LLM_MIN_INTERVAL_S = float(os.getenv("LLM_MIN_INTERVAL_S", 6.5))  # stay under free-tier RPM
LIVE_PAIRS = int(os.getenv("LIVE_PAIRS", 60))     # pairs replayed against the real LLM
SYSTEM_PROMPT = "Answer the user's question concisely in 2-4 sentences."

# Paid-tier list prices (USD per 1M tokens) used ONLY to estimate what the
# requests would cost in production. The experiments themselves run on the
# free tier and cost nothing. Source: ai.google.dev/gemini-api/docs/pricing
PRICES_PER_1M = {
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-3-flash-preview": (0.50, 3.00),
}
