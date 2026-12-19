"""Sanity check: Python version, libraries and folder layout."""
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIBS = ["fastapi", "uvicorn", "pydantic", "dotenv", "pandas", "numpy",
        "sklearn", "nltk", "requests", "httpx", "joblib", "matplotlib", "pytest"]
DIRS = ["backend/app", "backend/tests", "frontend", "data/processed", "data/knowledge_base", "data/models", "data/db", "scripts", "evaluation", "docs"]

ok = True
print(f"Python {sys.version.split()[0]}")
for lib in LIBS:
    try:
        m = importlib.import_module(lib)
        print(f"  [ok] {lib} {getattr(m, '__version__', '')}")
    except ImportError:
        ok = False
        print(f"  [MISSING] {lib}")
for d in DIRS:
    exists = (ROOT / d).is_dir()
    ok &= exists
    print(f"  [{'ok' if exists else 'MISSING'}] {d}/")
print("\nEnvironment ready." if ok else "\nSome checks failed.")
sys.exit(0 if ok else 1)
