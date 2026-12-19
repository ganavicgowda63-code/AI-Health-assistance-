"""Loading the saved Phase 4 model (EXPERIMENTAL symptom-category classifier).

Files in data/models/ (written by `python -m backend.app.ml.train_model`):
    tfidf_vectorizer.joblib   the TF-IDF vectoriser, fit on the training split only
    label_encoder.joblib      category name <-> integer
    multinomial_nb.joblib, logistic_regression.joblib, linear_svm.joblib   the three trained classifiers
    model_config.json         feature configuration, hyper-parameters, the selected model, the abstention threshold and how it was chosen
    training_metadata.json    data used, split configuration and seed, library versions, counts
    evaluation_results.json   the evaluation results of this model (full detail: evaluation/results/ml/)
    manifest.json             SHA-256 of every file above

SECURITY: .joblib files are Python pickles, and loading one can run code. They are therefore loaded ONLY after their SHA-256 matches manifest.json, and only from this project's own
folder (or a folder given explicitly by the developer). Never point this at a file from outside the project.

A missing, altered or unreadable model raises ModelNotAvailableError here; predict.py turns that into an abstention ("model_unavailable"), never a guess.
"""
from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

MODELS_DIR = Path(__file__).resolve().parents[3] / "data" / "models"
MODEL_FILES = {"vectorizer": "tfidf_vectorizer.joblib", "encoder": "label_encoder.joblib", "multinomial_nb": "multinomial_nb.joblib", "logistic_regression": "logistic_regression.joblib",
               "linear_svm": "linear_svm.joblib"}
JSON_FILES = ("model_config.json", "training_metadata.json", "evaluation_results.json")


class ModelNotAvailableError(RuntimeError):
    pass


@dataclass
class LoadedModel:
    model_name: str
    vectorizer: object
    encoder: object
    classifier: object
    classes: list[str]
    config: dict
    metadata: dict
    score_type: str                     # "probability" (top class probability) | "margin" (top decision score minus the runner-up)
    threshold: float
    threshold_info: dict
    models_dir: Path
    warnings: list[str] = field(default_factory=list)


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _verify(models_dir: Path) -> dict:
    manifest_path = models_dir / "manifest.json"
    if not manifest_path.is_file():
        raise ModelNotAvailableError(f"no trained model found in {models_dir} (run: python -m backend.app.ml.train_model)")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        files = manifest["files"]
    except (OSError, ValueError, KeyError) as exc:
        raise ModelNotAvailableError(f"manifest.json is unreadable ({type(exc).__name__})") from exc
    for name, expected in files.items():
        p = models_dir / name
        if not p.is_file():
            raise ModelNotAvailableError(f"{name} is missing from {models_dir}")
        if sha256_of(p) != expected:
            raise ModelNotAvailableError(f"{name} does not match its recorded SHA-256: the model files were changed after training; retrain or restore them")
    return manifest


@lru_cache(maxsize=4)
def _load(models_dir_str: str, model_name: str | None, mtime_key: float) -> LoadedModel:
    import joblib
    models_dir = Path(models_dir_str)
    manifest = _verify(models_dir)
    config = json.loads((models_dir / "model_config.json").read_text(encoding="utf-8"))
    metadata = json.loads((models_dir / "training_metadata.json").read_text(encoding="utf-8"))
    name = model_name or config["selected_model"]
    if name not in config["models"]:
        raise ModelNotAvailableError(f"unknown model {name!r}; available: {sorted(config['models'])}")
    try:
        vectorizer = joblib.load(models_dir / MODEL_FILES["vectorizer"])
        encoder = joblib.load(models_dir / MODEL_FILES["encoder"])
        classifier = joblib.load(models_dir / MODEL_FILES[name])
    except Exception as exc:                                             # noqa: BLE001  a damaged file must become "unavailable", not a crash
        raise ModelNotAvailableError(f"could not load the model files ({type(exc).__name__})") from exc
    classes = [str(c) for c in encoder.classes_]
    warnings: list[str] = []
    saved = manifest.get("library_versions", {})
    try:
        import sklearn
        if saved.get("scikit-learn") and saved["scikit-learn"] != sklearn.__version__:
            warnings.append(f"trained with scikit-learn {saved['scikit-learn']}, running {sklearn.__version__}")
    except ImportError:                                                  # pragma: no cover
        pass
    if saved.get("python") and saved["python"].split(".")[:2] != [str(sys.version_info.major), str(sys.version_info.minor)]:
        warnings.append(f"trained with Python {saved['python']}")
    spec = config["models"][name]
    ab = config["abstention"]["per_model"][name]
    return LoadedModel(model_name=name, vectorizer=vectorizer, encoder=encoder, classifier=classifier, classes=classes, config=config, metadata=metadata,
                       score_type=spec["score_type"], threshold=float(ab["threshold"]), threshold_info=ab, models_dir=models_dir, warnings=warnings)


def load_model(model_name: str | None = None, models_dir: Path | str | None = None) -> LoadedModel:
    """The selected model (or `model_name`), verified and cached. Raises ModelNotAvailableError if it cannot be trusted or read."""
    d = Path(models_dir or MODELS_DIR)
    m = d / "manifest.json"
    key = m.stat().st_mtime if m.is_file() else -1.0                    # retraining replaces the manifest, so the cache refreshes by itself
    return _load(str(d), model_name, key)


def clear_model_cache() -> None:
    _load.cache_clear()


def supported_categories(models_dir: Path | str | None = None) -> list[str]:
    return list(load_model(models_dir=models_dir).classes)
