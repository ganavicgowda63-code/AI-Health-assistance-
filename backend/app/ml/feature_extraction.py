"""TF-IDF feature extraction for the Phase 4 symptom-category model.

The configuration is fixed and recorded (it is saved with the model), not tuned on test data:

  ngram_range  (1, 2)   unigrams and bigrams, as required. Bigrams let "no neg_relief" and "chest tightness" act as units.
  min_df       2        a word or pair that appears in only ONE training text is dropped: single-occurrence strings are typos or one-offs, and with 63,000 training rows
                        the cut loses nothing a phrase repeated across texts would carry. (The vocabulary is small: 708 distinct words in the whole dataset, about 16,000 with pairs.)
  max_features 20000    an upper bound on memory, set above the observed vocabulary so it is not what decides which features exist.
  sublinear_tf True     1 + log(tf): a word repeated inside one short text does not dominate.
  norm         l2       every text becomes a unit vector, so long and short texts are comparable.
  lowercase    False    text_preprocessing has already lower-cased it (and tagged negations, which must not be altered).
  stop_words   None     "no", "not", "never", "without" and every other word are kept.

The vectoriser is FIT ONLY ON TRAINING TEXT (build_vectorizer() returns an unfitted one; the training code fits it on the training split of each fold and on the final training split).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer


@dataclass(frozen=True)
class FeatureConfig:
    ngram_range: tuple[int, int] = (1, 2)
    min_df: int = 2
    max_features: int = 20000
    sublinear_tf: bool = True
    norm: str = "l2"
    lowercase: bool = False
    token_pattern: str = r"(?u)\b\w\w+\b"        # words of 2+ characters: keeps "no", "not"; the negation tag "neg_x" is one token

    def to_dict(self) -> dict:
        d = asdict(self)
        d["ngram_range"] = list(self.ngram_range)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "FeatureConfig":
        d = dict(d)
        d["ngram_range"] = tuple(d["ngram_range"])
        return cls(**d)


def build_vectorizer(config: FeatureConfig | None = None) -> TfidfVectorizer:
    """An UNFITTED vectoriser. Fit it on training text only."""
    c = config or FeatureConfig()
    return TfidfVectorizer(ngram_range=c.ngram_range, min_df=c.min_df, max_features=c.max_features, sublinear_tf=c.sublinear_tf, norm=c.norm, lowercase=c.lowercase,
                           token_pattern=c.token_pattern, stop_words=None, dtype=np.float64)


def token_coverage(vectorizer: TfidfVectorizer, model_text: str) -> tuple[int, int]:
    """(words the vectoriser's vocabulary contains, words in the text), counting single words only. Used to notice input the model has no vocabulary for."""
    vocab = vectorizer.vocabulary_
    words = model_text.split()
    return sum(1 for w in words if w in vocab), len(words)
