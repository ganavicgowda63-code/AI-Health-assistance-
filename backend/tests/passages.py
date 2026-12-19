"""A stand-in for a retrieved passage, with the attributes the language-model wrappers read."""
from dataclasses import dataclass


@dataclass
class Hit:
    chunk_id: str
    doc_id: str
    title: str
    source: str
    url: str
    text: str
    score: float
    qtype: str = ""
    license: str = ""
    kind: str = ""
    dense: float = 0.0
