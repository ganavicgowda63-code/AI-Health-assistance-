"""How the Phase 4 model behaves on input it was NOT built for. No accuracy is claimed here, because none of these texts has a symptom-category label.

Three groups:
  non_medical               ordinary requests and chat, author-written. Wanted: abstain.
  conditions_not_categories diagnoses and topics that are not among the 105 symptom categories, author-written. Wanted: abstain or at most a related symptom category; never a disease name.
  other_register            real-looking patient descriptions from the OTHER Phase 2 text datasets (disease-labelled sets: gretelai, symptom2disease, the patient turns of medical_conversations),
                            a seeded sample read from data/processed/symptoms/ (read-only). They are written differently from the training templates. The probe reports how often the
                            model abstains and which categories it names; the category named is NOT checked against any label.
Used by train_model.py after training and by the tests (non_medical and conditions_not_categories only).
"""
from __future__ import annotations

import collections
from pathlib import Path

import numpy as np
import pandas as pd

from .data_preparation import ROOT
from .predict import predict_symptom_category

NON_MEDICAL = [
    "What is the capital of France?", "hello", "thank you very much", "asdfgh qwerty zxcvb", "12345 67890", "I want to book a flight to Delhi next week", "The weather is lovely today",
    "How do I renew my passport?", "Tell me a joke", "Where can I buy a laptop?", "Please summarise this document", "what time does the library open", "I love this song",
    "my phone battery is dead", "the match starts at six", "ok", "!!!", "How do I reset my password?", "Recommend a good book about history", "नमस्ते आप कैसे हैं",
]
CONDITIONS_NOT_CATEGORIES = [
    "I think I have diabetes", "I was diagnosed with malaria last year", "what is hypertension", "my doctor says I have arthritis", "I have been told it is tuberculosis",
    "I am pregnant and worried about my scan", "I need to refill my prescription", "I want to know about my blood test results", "my cholesterol is high", "I have a thyroid problem",
    "I have cancer", "typhoid fever in the family", "dengue is spreading in my city", "I had surgery on my knee", "is it chickenpox or measles",
]
SOURCES = {"gretelai": ("text_gretelai_symptom_to_diagnosis_clean.csv", "text"), "symptom2disease": ("text_symptom2disease_clean.csv", "text"),
           "medical_conversations (patient turns)": ("text_medical_conversations_clean.csv", "patient_text")}


def _run(texts, models_dir) -> dict:
    res = [predict_symptom_category(t, models_dir=models_dir) for t in texts]
    ab = [r["abstained"] for r in res]
    reasons = collections.Counter(r["abstain_reason"] for r in res if r["abstained"])
    named = collections.Counter(r["predicted_category"] for r in res if not r["abstained"])
    return {"n": len(res), "abstained": int(sum(ab)), "abstained_share": round(float(np.mean(ab)), 4), "abstain_reasons": dict(reasons), "categories_named": dict(named.most_common(12)),
            "answered_examples": [{"text": t, "category": r["predicted_category"], "score": r["confidence"]} for t, r in zip(texts, res) if not r["abstained"]][:8]}


def run_probe(models_dir: Path | None = None, per_source: int = 150, seed: int = 42) -> dict:
    out: dict = {"non_medical": _run(NON_MEDICAL, models_dir), "conditions_not_categories": _run(CONDITIONS_NOT_CATEGORIES, models_dir), "other_register": {}}
    base = ROOT / "data" / "processed" / "symptoms"
    for name, (fname, col) in SOURCES.items():
        p = base / fname
        if not p.is_file():
            continue
        df = pd.read_csv(p, usecols=[col]).dropna()
        texts = df[col].astype(str).sample(min(per_source, len(df)), random_state=seed).tolist()
        out["other_register"][name] = _run(texts, models_dir)
    tot = [out["non_medical"], out["conditions_not_categories"]] + list(out["other_register"].values())
    out["summary"] = {"non_medical_abstained": f"{out['non_medical']['abstained']}/{out['non_medical']['n']}",
                      "conditions_not_categories_abstained": f"{out['conditions_not_categories']['abstained']}/{out['conditions_not_categories']['n']}",
                      **{f"other_register[{k}]_abstained": f"{v['abstained']}/{v['n']}" for k, v in out["other_register"].items()}}
    out["note"] = "No accuracy is claimed: these texts carry no symptom-category label. The other-register texts are disease-labelled data written in styles unlike the training templates."
    return out
