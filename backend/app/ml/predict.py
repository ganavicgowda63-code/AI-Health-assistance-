"""Prediction interface of the Phase 4 symptom-category model (EXPERIMENTAL).

    from backend.app.ml.predict import predict_symptom_category
    predict_symptom_category("I have an itchy rash on my arm")

WHAT A PREDICTION IS: the model's best match among 105 symptom categories taken from one templated, synthetic dataset. It is NOT a diagnosis, NOT a risk level, and NOT advice.
WHAT IT MUST NEVER DO: replace, delay or override the emergency engine (backend/app/emergency). The caller must run the emergency engine FIRST; an ML category must never be used to
reassure anyone or to suppress an alert. This module imports nothing from the emergency, language-model, retrieval or hospital code: it cannot call them and they cannot call it by accident.

THE MODEL ABSTAINS (returns predicted_category = None) when:
  invalid_input        the value is missing, not text, empty, has no letters, or is longer than 2,000 characters
  model_unavailable    the model files are missing, changed or unreadable
  no_recognised_words  none of the text's words or word pairs is in the model's vocabulary (so there is nothing to base an answer on)
  low_confidence       the model's score for its best category is below the experimental threshold (selected on development data; see model_config.json and docs/ml/phase4_model_evaluation.md)
  internal_error       anything unexpected went wrong (never raised to the caller)

THE SCORE is NOT the probability that a person has any condition, and not a calibrated probability at all: for Naive Bayes and Logistic Regression it is the model's top-class
probability under its own assumptions, for the linear SVM it is the gap between its best and second-best decision scores. Scores of different models are not comparable.
"""
from __future__ import annotations

import logging

import numpy as np

from .feature_extraction import token_coverage
from .model_loader import LoadedModel, ModelNotAvailableError, load_model
from .text_preprocessing import prepare_text

log = logging.getLogger("healthcare.ml")

MODEL_STATUS = "experimental"
INTENDED_USE = ("Experimental research component: matches a short symptom description to one of the symptom categories in its training data, to study text classification. "
                "Not for diagnosis, triage, treatment advice or any decision about a person's care.")
LIMITATIONS = [
    "Trained on one templated, synthetic dataset (about 512 distinct symptom phrases repeated in many sentence templates); it recognises wording it has seen and is weak on new wording.",
    "On phrases it had never seen, it agreed with the dataset labels less than half the time (see docs/ml/phase4_model_evaluation.md): a returned category is a guess about wording, not a finding about a person.",
    "The categories are the dataset's own labels (some overlap, e.g. several breathing or pain categories); they are not a clinical classification and have not been reviewed by a clinician.",
    "The score is not the probability that a person has any condition.",
    "It matches words, not meaning: a non-medical sentence that shares a word with a category (for example 'what time does the library open' with 'open wound') can still be given a category. "
    "The abstention rule is a confidence rule, not a detector of out-of-scope input.",
    "It does not understand negation: negated symptom words are set aside, not interpreted. It is English only.",
    "The emergency check must run first. This result must never be used to reassure anyone or to suppress an emergency alert.",
]
REASON_TEXT = {
    "invalid_input": "The input is missing, empty, not text, has no letters, or is too long, so no category is returned.",
    "model_unavailable": "The model could not be loaded or failed its integrity check, so no category is returned.",
    "no_recognised_words": "None of the words in this text is in the model's vocabulary, so there is nothing to base a category on.",
    "low_confidence": "The model's score is below its experimental threshold, so it declines to name a category rather than guess.",
    "internal_error": "An unexpected error occurred, so no category is returned.",
}


def compute_scores(clf, score_type: str, X) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(abstention_score, best_class_index, per-class score matrix) for the rows of X. For probability models the score is the top probability; for the SVM, the margin."""
    if score_type == "probability":
        P = clf.predict_proba(X)
        order = np.argsort(-P, axis=1)
        best = order[:, 0]
        return P[np.arange(P.shape[0]), best], best, P
    D = clf.decision_function(X)
    order = np.argsort(-D, axis=1)
    top, second = D[np.arange(D.shape[0]), order[:, 0]], D[np.arange(D.shape[0]), order[:, 1]]
    return top - second, order[:, 0], D


def _scores(lm: LoadedModel, X) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    return compute_scores(lm.classifier, lm.score_type, X)


def raw_scores(lm: LoadedModel, model_texts: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """(best class indices, abstention scores) for already-prepared model texts. Used by the evaluation code; not for end users."""
    X = lm.vectorizer.transform(model_texts)
    score, best, _ = _scores(lm, X)
    return best, score


def _base_result(model_name: str, threshold: float | None, basis: str | None) -> dict:
    return {"predicted_category": None, "model_name": model_name, "model_status": MODEL_STATUS, "abstained": True, "abstain_reason": None, "confidence": None,
            "confidence_type": None, "confidence_meaning": ("a relative score for the best of the supported categories; it is NOT the probability that a person has any condition "
                                                            "and it is not a calibrated probability"),
            "threshold": threshold, "threshold_basis": basis, "decision_info": {}, "supported_categories": None, "explanation": "", "limitations": LIMITATIONS,
            "intended_use": INTENDED_USE, "not_medical_advice": True, "emergency_check_required_first": True}


def predict_symptom_category(text, model_name: str | None = None, top_k: int = 3, models_dir=None) -> dict:
    """Classify one symptom description, or abstain. Never raises. See the module docstring for the meaning of every field."""
    try:
        return _predict(text, model_name, top_k, models_dir)
    except Exception as exc:                                             # noqa: BLE001  a classifier must degrade to "no answer", not an exception
        log.error("ml prediction failed type=%s", type(exc).__name__)
        r = _base_result(model_name or "unknown", None, None)
        r.update(abstain_reason="internal_error", explanation=REASON_TEXT["internal_error"], decision_info={"error_type": type(exc).__name__})
        return r


def _predict(text, model_name, top_k, models_dir=None) -> dict:
    prepared = prepare_text(text)
    try:
        lm = load_model(model_name, models_dir)
    except ModelNotAvailableError as exc:
        r = _base_result(model_name or "unknown", None, None)
        r.update(abstain_reason="model_unavailable", explanation=REASON_TEXT["model_unavailable"], decision_info={"problem": str(exc)[:200], "input_valid": prepared.valid})
        return r
    basis = lm.threshold_info.get("selection_rule")
    r = _base_result(lm.model_name, lm.threshold, basis)
    r["supported_categories"] = len(lm.classes)
    r["confidence_type"] = lm.score_type
    info = {"input_valid": prepared.valid, "negation_detected": prepared.negation_detected, "words": prepared.n_words}
    r["decision_info"] = info
    if lm.warnings:
        info["model_warnings"] = lm.warnings
    if not prepared.valid:
        info["input_problem"] = prepared.problem
        r.update(abstain_reason="invalid_input", explanation=REASON_TEXT["invalid_input"])
        return r
    X = lm.vectorizer.transform([prepared.model_text])
    known, total = token_coverage(lm.vectorizer, prepared.model_text)
    info.update(words_in_vocabulary=known, words_total=total)
    if X.nnz == 0:
        r.update(abstain_reason="no_recognised_words", explanation=REASON_TEXT["no_recognised_words"])
        _note_negation(r, prepared)
        return r
    score, best, matrix = _scores(lm, X)
    score, best = float(score[0]), int(best[0])
    info["best_score_before_threshold"] = round(score, 4)
    if score < lm.threshold:
        r.update(abstain_reason="low_confidence", explanation=REASON_TEXT["low_confidence"])
        _note_negation(r, prepared)
        return r
    row = matrix[0]
    order = np.argsort(-row)[: max(1, int(top_k))]
    r.update(predicted_category=lm.classes[best], abstained=False, abstain_reason=None, confidence=round(score, 4),
             explanation="Best match among the supported symptom categories. It is a statement about the wording of the text, not about any person's health.")
    info["top_categories"] = [{"category": lm.classes[int(i)], "score": round(float(row[int(i)]), 4)} for i in order]
    _note_negation(r, prepared)
    return r


def _note_negation(r: dict, prepared) -> None:
    if prepared.negation_detected:
        r["explanation"] = (r["explanation"] + " The text contains a negation (such as no, not, never, without); this model does not interpret negated statements, "
                            "and the words a negation governs are set aside.").strip()
