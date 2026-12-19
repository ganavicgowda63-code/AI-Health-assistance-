"""Phase 4 tests: the EXPERIMENTAL symptom-category model (backend/app/ml).

WHAT PASSING MEANS. These tests show that the code behaves as designed: it preprocesses text consistently, keeps negations, never lets leakage back in, loads only a verified model,
returns a well-formed answer, abstains when it should, and stays independent of the emergency engine. They do NOT show that the model is medically accurate (it is not claimed to be:
see docs/ml/phase4_model_evaluation.md). No emergency message is used here to demonstrate the model's accuracy; the model has no role in emergencies.

The tests that need the trained model use the files in data/models/ (written by `python -m backend.app.ml.train_model`). If they are missing the first test fails with that instruction.
"""
from __future__ import annotations

import ast
import copy
import dataclasses
import json
import math
import shutil
from pathlib import Path

import numpy as np
import pytest

from backend.app.ml import predict as predict_module
from backend.app.ml.data_preparation import SplitConfig, load_dataset, plan_splits, prepare_dataset
from backend.app.ml.feature_extraction import FeatureConfig, build_vectorizer, token_coverage
from backend.app.ml.model_loader import MODELS_DIR, ModelNotAvailableError, clear_model_cache, load_model, supported_categories
from backend.app.ml.predict import LIMITATIONS, compute_scores, predict_symptom_category
from backend.app.ml.text_preprocessing import (MAX_CHARS, NEGATION_CUES, clean_value, inspect_duplicates, mark_negation, normalize_text, prepare_text, preprocess_series, to_model_text)

ROOT = Path(__file__).resolve().parents[2]
ML_DIR = ROOT / "backend" / "app" / "ml"
REQUIRED = {"predicted_category", "model_name", "model_status", "abstained", "abstain_reason", "confidence", "confidence_type", "confidence_meaning", "threshold", "threshold_basis",
            "decision_info", "supported_categories", "explanation", "limitations", "intended_use", "not_medical_advice", "emergency_check_required_first"}
DISEASE_NAMES = {"diabetes", "malaria", "typhoid", "dengue", "tuberculosis", "hypertension", "arthritis", "pneumonia", "jaundice", "psoriasis", "cancer", "chicken pox"}


@pytest.fixture(scope="module")
def model():
    try:
        return load_model()
    except ModelNotAvailableError as exc:                                  # pragma: no cover
        pytest.fail(f"the trained model is missing or damaged ({exc}); run: python -m backend.app.ml.train_model")


def answered_example(model) -> tuple[str, str]:
    """A message the saved model answers (found, not assumed), so tests do not hard-code which wording the model happens to accept."""
    for text in ["I have been coughing a lot", "I feel dizzy", "I have a cough", "my stomach hurts a lot", "I have a fever", "I have a rash", "I feel nauseous", "I keep vomiting"]:
        r = predict_symptom_category(text)
        if not r["abstained"]:
            return text, r["predicted_category"]
    pytest.fail("the saved model abstained on every probe sentence; the threshold or the model is broken")


# ============================================================================================ 1. valid symptom text
def test_the_trained_model_is_present_and_loads(model):
    assert model.model_name in {"multinomial_nb", "logistic_regression", "linear_svm"}
    assert len(model.classes) == 105 and model.threshold_info["selection_rule"]


def test_valid_symptom_text_gets_a_supported_category_or_an_abstention(model):
    text, cat = answered_example(model)
    r = predict_symptom_category(text)
    assert r["abstained"] is False and r["abstain_reason"] is None
    assert r["predicted_category"] in supported_categories() and cat == r["predicted_category"]
    assert r["confidence"] is not None and r["confidence"] >= r["threshold"]
    assert 1 <= len(r["decision_info"]["top_categories"]) <= 3 and r["decision_info"]["top_categories"][0]["category"] == r["predicted_category"]


@pytest.mark.parametrize("text", ["I have a sore throat and a runny nose", "my knee hurts when I walk", "I have an itchy rash on my arm", "feeling very tired for three days", "I keep getting headaches"])
def test_every_answer_is_a_supported_category_or_none(text):
    r = predict_symptom_category(text)
    assert r["predicted_category"] is None or r["predicted_category"] in supported_categories()
    assert r["abstained"] == (r["predicted_category"] is None)


# ============================================================================================ 2. empty input, 4. missing values
@pytest.mark.parametrize("bad,problem", [("", "empty"), ("   ", "empty"), ("\n\t", "empty"), (None, "missing"), (float("nan"), "missing"), (123, "not_text"), (4.5, "not_text"), ([], "not_text"),
                                          ({}, "not_text"), (b"cough", "not_text"), ("12345 !!!", "no_letters"), ("😀😀", "no_letters"), ("x" * (MAX_CHARS + 1), "too_long")])
def test_empty_missing_and_unusable_input_abstains_and_never_raises(bad, problem):
    r = predict_symptom_category(bad)                                      # type: ignore[arg-type]
    assert r["abstained"] is True and r["predicted_category"] is None and r["abstain_reason"] == "invalid_input"
    assert r["decision_info"]["input_problem"] == problem and r["confidence"] is None
    assert r["explanation"]


def test_missing_values_in_a_column_do_not_break_preprocessing():
    out = preprocess_series(["I have a cough", None, float("nan"), "", 5, "no fever"])
    assert out[0] == "i have cough" or "cough" in out[0]
    assert out[1] == out[2] == out[3] == out[4] == ""
    assert clean_value(None) == ("", "missing") and clean_value(7)[1] == "not_text" and clean_value("  ")[1] == "empty"


# ============================================================================================ 3. unknown symptom description
@pytest.mark.parametrize("text", ["What is the capital of France?", "hello", "asdfgh qwerty zxcvb", "the match starts at six", "How do I reset my password?", "thank you very much", "Tell me a joke"])
def test_unknown_or_non_medical_text_abstains(text):
    r = predict_symptom_category(text)
    assert r["abstained"] is True and r["predicted_category"] is None
    assert r["abstain_reason"] in {"no_recognised_words", "low_confidence"}


@pytest.mark.parametrize("text", ["I want to book a flight to Delhi next week", "what time does the library open"])
def test_documented_limit_non_medical_text_that_shares_words_with_a_category_can_still_be_answered(text):
    """A KNOWN WEAKNESS, recorded rather than hidden (docs/ml/phase4_model_evaluation.md): the abstention rule is a confidence rule, not a domain detector. If a future change makes these
    abstain, this test should be updated to say so. Whatever the model does, the answer must still be well formed and flagged experimental."""
    r = predict_symptom_category(text)
    assert r["predicted_category"] is None or r["predicted_category"] in supported_categories()
    assert r["model_status"] == "experimental" and r["not_medical_advice"] is True
    assert any("not a detector of out-of-scope input" in s for s in r["limitations"])


def test_words_the_model_has_never_seen_give_no_recognised_words():
    r = predict_symptom_category("qzxv wplk jrtm")
    assert r["abstained"] and r["abstain_reason"] == "no_recognised_words" and r["decision_info"]["words_in_vocabulary"] == 0


# ============================================================================================ 5. low-confidence prediction
def test_a_score_below_the_threshold_abstains_with_low_confidence(model, monkeypatch):
    text, cat = answered_example(model)
    strict = dataclasses.replace(model, threshold=1e9)
    monkeypatch.setattr(predict_module, "load_model", lambda name=None, models_dir=None: strict)
    r = predict_symptom_category(text)
    assert r["abstained"] and r["abstain_reason"] == "low_confidence" and r["predicted_category"] is None and r["confidence"] is None
    assert r["decision_info"]["best_score_before_threshold"] is not None                       # the reason is explainable
    lax = dataclasses.replace(model, threshold=-1e9)
    monkeypatch.setattr(predict_module, "load_model", lambda name=None, models_dir=None: lax)
    assert predict_symptom_category(text)["abstained"] is False


def test_the_threshold_was_chosen_on_development_data_and_is_documented(model):
    info = model.threshold_info
    assert "DEVELOPMENT" in info["selection_rule"] and "never on the test set" in info["selection_rule"]
    assert info["test_check"]["note"].startswith("reported for information") and 0 < info["min_coverage"] < 1
    assert info["dev_accuracy_answered"] >= info["dev_accuracy_if_answering_everything"]      # abstaining must not make the answered part worse than answering everything
    cfg = json.loads((MODELS_DIR / "model_config.json").read_text(encoding="utf-8"))
    assert "not a clinical value" in cfg["abstention"]["per_model"][model.model_name]["selection_rule"]


# ============================================================================================ 6. model loading
def test_all_three_models_load_with_the_same_vectoriser_and_labels():
    for name in ("multinomial_nb", "logistic_regression", "linear_svm"):
        lm = load_model(name)
        assert lm.model_name == name and len(lm.classes) == 105 and hasattr(lm.vectorizer, "vocabulary_")
        assert len(lm.classifier.classes_) == 105
    assert load_model("multinomial_nb").classes == load_model("linear_svm").classes


def test_an_unknown_model_name_is_refused():
    with pytest.raises(ModelNotAvailableError):
        load_model("random_forest")


def test_a_missing_model_directory_gives_an_abstention_not_an_error(tmp_path):
    r = predict_symptom_category("I have a cough", models_dir=tmp_path)
    assert r["abstained"] and r["abstain_reason"] == "model_unavailable" and r["predicted_category"] is None


def test_a_changed_model_file_is_refused_before_it_is_loaded(tmp_path):
    d = tmp_path / "models"
    shutil.copytree(MODELS_DIR, d)
    (d / "logistic_regression.joblib").write_bytes(b"not a model")          # a tampered pickle must never reach joblib.load
    clear_model_cache()
    with pytest.raises(ModelNotAvailableError, match="SHA-256"):
        load_model("logistic_regression", d)
    r = predict_symptom_category("I have a cough", model_name="logistic_regression", models_dir=d)
    assert r["abstained"] and r["abstain_reason"] == "model_unavailable"
    clear_model_cache()


def test_the_manifest_covers_every_saved_file():
    manifest = json.loads((MODELS_DIR / "manifest.json").read_text(encoding="utf-8"))
    on_disk = {p.name for p in MODELS_DIR.iterdir() if p.is_file() and p.name != "manifest.json"}
    assert set(manifest["files"]) == on_disk
    for expected in ("tfidf_vectorizer.joblib", "label_encoder.joblib", "model_config.json", "training_metadata.json", "evaluation_results.json", "multinomial_nb.joblib",
                     "logistic_regression.joblib", "linear_svm.joblib"):
        assert expected in on_disk


# ============================================================================================ 7. prediction consistency
def test_the_same_input_gives_the_same_answer(model):
    text, _ = answered_example(model)
    a, b = predict_symptom_category(text), predict_symptom_category(text)
    assert a == b


def test_wording_that_normalises_the_same_gives_the_same_answer(model):
    text, _ = answered_example(model)
    variants = [text.upper(), "  " + text + "  ", text.replace(" ", "   "), text + "!!!", "“" + text + "”"]
    base = predict_symptom_category(text)
    for v in variants:
        r = predict_symptom_category(v)
        assert (r["predicted_category"], r["abstained"]) == (base["predicted_category"], base["abstained"]), v
        assert r["confidence"] == base["confidence"]


def test_a_reloaded_model_gives_the_same_answer(model):
    text, _ = answered_example(model)
    before = predict_symptom_category(text)
    clear_model_cache()
    assert predict_symptom_category(text) == before


def test_scores_are_probabilities_or_margins_and_finite(model):
    X = model.vectorizer.transform(["i have cough", "head ache", "qzxv"])
    score, best, matrix = compute_scores(model.classifier, model.score_type, X)
    assert np.all(np.isfinite(score)) and matrix.shape == (3, 105) and best.shape == (3,)
    if model.score_type == "probability":
        assert np.allclose(matrix.sum(axis=1), 1.0) and np.all((score >= 0) & (score <= 1))
    else:
        assert np.all(score >= 0)


# ============================================================================================ 8. output structure
def test_the_result_has_the_documented_structure_and_is_json_serialisable(model):
    for text in [answered_example(model)[0], "", "hello", None]:
        r = predict_symptom_category(text)
        assert REQUIRED <= set(r)
        assert isinstance(r["abstained"], bool) and r["model_status"] == "experimental" and r["not_medical_advice"] is True and r["emergency_check_required_first"] is True
        assert r["limitations"] == LIMITATIONS and r["intended_use"] and r["confidence_meaning"]
        assert "probability that a person has" in r["confidence_meaning"] or "NOT the probability" in r["confidence_meaning"]
        assert (r["predicted_category"] is None) == r["abstained"] and (r["abstain_reason"] is None) == (not r["abstained"])
        json.dumps(r)


def test_the_result_never_contains_diagnosis_advice_or_treatment_fields(model):
    r = predict_symptom_category(answered_example(model)[0])
    for forbidden in ("diagnosis", "disease", "treatment", "medication", "advice", "risk", "severity", "urgency", "probability_of_condition"):
        assert forbidden not in " ".join(k for k in r if k != "not_medical_advice").lower()           # the one key that mentions advice says there is none
    text = " ".join(r["limitations"]).lower() + " " + r["intended_use"].lower()
    assert "not for diagnosis" in text and "emergency check must run first" in text


def test_the_limitation_wording_matches_the_saved_evaluation(model):
    res = json.loads((ROOT / "evaluation" / "results" / "ml" / "results.json").read_text(encoding="utf-8"))
    acc = res["test"]["models"][res["test"]["selected_model"]]["metrics"]["accuracy"]
    assert acc < 0.5, "the limitation text says the model agreed with the labels less than half the time on unseen phrases; update predict.LIMITATIONS if that is no longer true"


# ============================================================================================ 9. negation preservation
def test_negation_words_survive_preprocessing():
    for text in ["I have no fever", "I do not have a cough", "never had chest pain", "a headache without nausea", "I cannot sleep", "it isn't painful", "I don't feel dizzy"]:
        n = normalize_text(text)
        assert any(w in n.split() for w in ("no", "not", "never", "without", "cannot")), (text, n)
        assert any(w in prepare_text(text).model_text.split() for w in ("no", "not", "never", "without", "cannot")), text
    for cue in ("no", "not", "never", "without"):
        assert cue in NEGATION_CUES
    assert normalize_text("can't") == "cannot" and normalize_text("don't") == "do not" and normalize_text("isn't") == "is not"


def test_no_stop_word_or_medical_word_is_removed():
    p = prepare_text("My throat is sore and I have no cough, but not a fever")
    assert p.model_text.split()[:2] == ["my", "throat"]
    for w in ("my", "throat", "is", "sore", "and", "have", "no", "but", "not", "fever"):
        assert w in p.normalized.split() or ("neg_" + w) in p.model_text.split() or w in p.model_text.split()


def test_words_after_a_negation_are_tagged_until_a_boundary_or_contrast():
    assert mark_negation("no fever")[0] == "no neg_fever"
    assert mark_negation("i do not have a cough")[0] == "i do not neg_have neg_a neg_cough"
    assert mark_negation("no fever but cough")[0] == "no neg_fever but cough"                  # "but" ends the reach
    assert mark_negation("no fever . cough")[0] == "no neg_fever . cough"                      # a sentence mark ends it
    assert mark_negation("no relief from the pain in my back")[0].split()[-1] == "back"        # only three words are governed
    assert mark_negation("i cannot sleep")[0] == "i cannot sleep"                              # an inability is the symptom, not a negated one
    assert mark_negation("headache and fever")[1] is False
    assert to_model_text("no neg_fever . cough ,") == "no neg_fever cough"


def test_a_negated_symptom_does_not_vote_for_that_symptom(model):
    text, cat = answered_example(model)
    base = predict_symptom_category(text)
    negated = predict_symptom_category("I do not have " + text.lower().replace("i have ", "").replace("i feel ", "").replace("i keep ", ""))
    assert negated["decision_info"]["negation_detected"] is True and base["decision_info"]["negation_detected"] is False
    assert negated["predicted_category"] != cat or negated["abstained"]
    assert "negation" in negated["explanation"].lower()


def test_a_symptom_word_and_its_negated_form_are_different_features():
    assert prepare_text("fever").model_text == "fever" and prepare_text("no fever").model_text == "no neg_fever"
    v = build_vectorizer().fit(["fever and cough", "neg_fever cough", "fever cough", "neg_fever cough again"])
    assert "neg_fever" in v.vocabulary_ and "fever" in v.vocabulary_


# ============================================================================================ 10. unsupported categories
@pytest.mark.parametrize("text", ["I think I have diabetes", "I was diagnosed with malaria last year", "my doctor says it is tuberculosis", "is it chicken pox or measles", "I have cancer", "what is hypertension"])
def test_disease_names_are_never_returned_as_a_category(text):
    r = predict_symptom_category(text)
    assert r["predicted_category"] is None or r["predicted_category"] not in DISEASE_NAMES
    assert r["predicted_category"] is None or r["predicted_category"] in supported_categories()


def test_the_supported_categories_are_the_datasets_symptom_categories_and_include_no_disease_name():
    cats = supported_categories()
    assert len(cats) == 105 and len(set(cats)) == 105
    assert not (set(cats) & DISEASE_NAMES)
    assert {"cough", "fever", "rash", "nausea"} <= set(cats)


def test_asking_for_an_unsupported_number_of_top_categories_is_safe(model):
    text, _ = answered_example(model)
    for k in (0, 1, 3, 500):
        r = predict_symptom_category(text, top_k=k)
        assert not r["abstained"] and 1 <= len(r["decision_info"]["top_categories"]) <= 105


# ============================================================================================ preprocessing
def test_original_is_untouched_and_normalisation_is_consistent():
    raw = "  I CAN'T  sleep!!  My back hurts...  "
    p = prepare_text(raw)
    assert p.original == raw and p.normalized == "i cannot sleep ! ! my back hurts . . ." or p.normalized.startswith("i cannot sleep")
    assert p.model_text == "i cannot sleep my back hurts" and p.valid and p.n_words == 6
    assert prepare_text(" i   cannot sleep, my BACK hurts ").model_text == p.model_text


def test_unicode_and_odd_whitespace_are_handled():
    assert prepare_text("chest pain​").model_text == "chest pain"
    assert prepare_text("I can’t breathe").model_text == "i cannot breathe"
    assert normalize_text("“knee” – pain") == "knee pain" or "knee" in normalize_text("“knee” – pain")


def test_duplicate_inspection_finds_normalised_duplicates_and_label_conflicts():
    d = inspect_duplicates(["Cough!", "cough", "Fever", "fever ", "rash"], ["a", "b", "c", "c", "d"])
    assert d["rows"] == 5 and d["distinct_normalised_texts"] == 3 and d["duplicate_rows"] == 2
    assert d["texts_under_several_labels"] == 1 and d["rows_in_conflict"] == 2


def test_preprocessing_never_modifies_the_input_dataset_files():
    p = ROOT / "data" / "processed" / "symptoms" / "text_symptom_labels_augmented_clean.csv"
    before = p.stat().st_mtime_ns
    prepare_dataset(load_dataset(p))
    assert p.stat().st_mtime_ns == before


# ============================================================================================ features and leakage
def test_feature_configuration_is_the_documented_one_and_the_vectoriser_starts_unfitted():
    c = FeatureConfig()
    assert c.ngram_range == (1, 2) and c.min_df == 2 and c.max_features == 20000 and c.sublinear_tf and c.lowercase is False
    v = build_vectorizer(c)
    assert not hasattr(v, "vocabulary_") and v.get_params()["stop_words"] is None and v.get_params()["ngram_range"] == (1, 2)
    d = c.to_dict()
    assert FeatureConfig.from_dict(json.loads(json.dumps(d))) == c


def test_the_saved_vectoriser_uses_the_recorded_configuration(model):
    cfg = FeatureConfig.from_dict(model.config["feature_config"])
    p = model.vectorizer.get_params()
    assert (p["ngram_range"], p["min_df"], p["max_features"], p["sublinear_tf"]) == (cfg.ngram_range, cfg.min_df, cfg.max_features, cfg.sublinear_tf)
    assert any(" " in t for t in model.vectorizer.vocabulary_) and any(t in model.vectorizer.vocabulary_ for t in ("no", "not"))      # bigrams exist and negation words were kept


@pytest.fixture(scope="module")
def plan():
    cfg = SplitConfig()
    frame, report = prepare_dataset(load_dataset(), cfg)
    return plan_splits(frame, cfg), report


def test_no_phrase_group_and_no_text_is_in_both_the_development_and_test_sets(plan):
    pl, _ = plan
    dev, test = pl[pl["part"] == "dev"], pl[pl["part"] == "test"]
    assert not (set(dev["group"]) & set(test["group"]))
    assert not (set(dev["normalized"]) & set(test["normalized"]))
    assert len(dev) + len(test) == len(pl) and len(test) > 0


def test_every_scored_category_keeps_at_least_two_phrases_for_training_and_one_for_testing(plan):
    pl, _ = plan
    per = pl.groupby("label")["group"].nunique()
    test_labels = set(pl.loc[pl["part"] == "test", "label"])
    for lab in test_labels:
        dev_groups = pl[(pl["label"] == lab) & (pl["part"] == "dev")]["group"].nunique()
        assert dev_groups >= 2 and per[lab] >= 3, lab
    single = set(per[per == 1].index)
    assert single and not (single & test_labels)                       # single-phrase categories are trained on, never scored


def test_cross_validation_folds_never_put_a_phrase_on_both_sides(plan):
    pl, _ = plan
    dev = pl[pl["part"] == "dev"].reset_index(drop=True)
    from backend.app.ml.data_preparation import cv_folds
    seen_fold_rows = 0
    for tr, te, f in cv_folds(dev, 5):
        assert not (set(dev.loc[tr, "group"]) & set(dev.loc[te, "group"]))
        assert set(dev.loc[te, "fold"]) == {f}
        seen_fold_rows += len(te)
    assert seen_fold_rows == int((dev["fold"] >= 0).sum())             # every scored row is tested exactly once


def test_the_split_is_reproducible_and_the_seed_is_recorded(plan, model):
    pl, _ = plan
    again, _ = prepare_dataset(load_dataset(), SplitConfig())
    pl2 = plan_splits(again, SplitConfig())
    assert pl["part"].tolist() == pl2["part"].tolist() and pl["fold"].tolist() == pl2["fold"].tolist()
    assert model.metadata["seed"] == 42 and model.metadata["split_config"]["seed"] == 42 and model.metadata["split_config"]["n_folds"] == 5


def test_the_vectoriser_was_fit_on_training_text_only(plan, model):
    pl, _ = plan
    dev_words = {w for t in pl.loc[pl["part"] == "dev", "model_text"] for w in t.split()}
    test_only = {w for t in pl.loc[pl["part"] == "test", "model_text"] for w in t.split()} - dev_words
    assert test_only, "the held-out phrases should contain words that never occur in training"
    leaked = [w for w in test_only if w in model.vectorizer.vocabulary_]
    assert not leaked, f"words that occur only in the test texts are in the saved vocabulary: {leaked[:10]}"


def test_the_saved_metadata_records_what_was_trained_on(model):
    m = model.metadata
    assert m["trained_on"].startswith("development rows only") and m["labels_total"] == 105 and m["labels_scored_on_test"] + len(m["labels_not_scoreable"]) == 105
    assert m["data_file"].endswith("text_symptom_labels_augmented_clean.csv") and len(m["data_file_sha256"]) == 64
    assert "private study" in m["data_licence_note"]


def test_the_saved_test_results_can_be_reproduced_from_the_saved_model():
    from backend.app.ml.evaluate_model import main
    assert main() == 0


def test_training_building_blocks_run_on_a_toy_fixture():
    """Plumbing only: six invented strings that test the code path, never used for the model (which is trained on the Phase 2 data only)."""
    from backend.app.ml.train_model import SCORE_TYPE, make_classifier
    texts = ["cough dry", "cough wet", "rash itchy", "rash red", "nausea mild", "nausea morning"] * 3
    y = np.array([0, 0, 1, 1, 2, 2] * 3)
    v = build_vectorizer(FeatureConfig(min_df=1))
    X = v.fit_transform(texts)
    for name, params in (("multinomial_nb", {"alpha": 0.1}), ("logistic_regression", {"C": 1.0}), ("linear_svm", {"C": 1.0})):
        clf = make_classifier(name, params).fit(X, y)
        score, best, m = compute_scores(clf, SCORE_TYPE[name], v.transform(["cough dry", "rash"]))
        assert list(best) == [0, 1] and m.shape == (2, 3) and np.all(np.isfinite(score))
    assert token_coverage(v, "cough zzz") == (1, 2)


# ============================================================================================ independence and safety
FORBIDDEN = {"emergency", "llm", "rag", "nlp", "places", "ollama", "anthropic", "requests", "httpx", "urllib", "socket", "fastapi", "starlette", "api", "auth", "torch", "transformers",
             "sentence_transformers", "ml"}      # "ml" = the older top-level package; the relative imports inside backend/app/ml are checked separately


def _imports(path: Path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield 0, a.name
        elif isinstance(node, ast.ImportFrom):
            yield node.level, (node.module or "")


@pytest.mark.parametrize("module", sorted(p.name for p in ML_DIR.glob("*.py")))
def test_the_ml_package_imports_nothing_from_the_emergency_engine_the_llm_retrieval_hospital_or_web_code(module):
    for level, name in _imports(ML_DIR / module):
        top = name.split(".")[0]
        if level >= 2:
            pytest.fail(f"{module} reaches outside the ml package ({'.' * level}{name})")
        if level == 1:
            assert top in {"", "text_preprocessing", "feature_extraction", "data_preparation", "evaluate_model", "model_loader", "predict", "train_model", "unsupported_input_probe"}, (module, name)
            continue
        assert top not in FORBIDDEN, f"{module} imports {name}"


def test_no_emergency_or_api_module_imports_the_ml_package():
    """Only the assistant uses the ML model: the emergency engine, the API layer, the language-model code and the app object never import it."""
    for path in list((ROOT / "backend" / "app" / "emergency").glob("*.py")) + list((ROOT / "backend" / "app" / "api").glob("*.py")) + [ROOT / "backend" / "app" / "main.py"] + \
            list((ROOT / "backend" / "app" / "llm").glob("*.py")):
        for level, name in _imports(path):
            parts = name.split(".")
            assert not (level and parts[0] == "ml") and not name.startswith("backend.app.ml"), f"{path.name} imports the new ML package"


def test_the_emergency_engine_answers_the_same_with_the_ml_package_loaded(model):
    from backend.app.emergency.emergency_detector import detect_emergency
    text = "My face is drooping and I cannot speak properly."
    before = detect_emergency(text)
    predict_symptom_category("I have a cough")                              # the ML model runs; it cannot influence the rule engine
    assert detect_emergency(text) == before and before["risk_level"] == "emergency"


def test_the_ml_answer_never_claims_to_override_or_replace_the_emergency_check(model):
    r = predict_symptom_category(answered_example(model)[0])
    assert r["emergency_check_required_first"] is True
    assert any("emergency check must run first" in s.lower() for s in r["limitations"])
    assert "override" not in json.dumps(r).lower() or "never" in json.dumps(r).lower()


def test_the_documented_results_exist_and_say_what_the_numbers_are():
    res = json.loads((ROOT / "evaluation" / "results" / "ml" / "results.json").read_text(encoding="utf-8"))
    assert res["protocol_a_random_rows_LEAKY"] and res["test"]["models"] and res["abstention"] and res["unsupported_input_probe"]
    for m, v in res["test"]["models"].items():
        assert 0 <= v["metrics"]["accuracy"] <= 1 and not math.isnan(v["metrics"]["macro_f1"])
        lo, hi = v["bootstrap"]["macro_f1_95ci"]
        assert lo <= hi
    assert res["leakage_check"]["random_row_split"]["share_with_a_phrase_group_also_in_training"] > 0.9
    assert res["leakage_check"]["phrase_group_split"]["share_with_a_phrase_group_also_in_training"] == 0.0
