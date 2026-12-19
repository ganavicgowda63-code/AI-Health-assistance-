"""Word stems used by the sentence checks."""
import re
from functools import lru_cache

from nltk.stem import PorterStemmer
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS

_stem = PorterStemmer().stem
_TOKEN = re.compile(r"[a-z0-9]+")


@lru_cache(maxsize=200_000)
def stem(word: str) -> str:
    return _stem(word)


def tokenize(text: str) -> list[str]:
    """Stemmed words, without common English words and single characters."""
    return [stem(w) for w in _TOKEN.findall(text.lower()) if w not in ENGLISH_STOP_WORDS and len(w) > 1]
