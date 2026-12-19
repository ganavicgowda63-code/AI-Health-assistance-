"""The WHO fact sheets and NHS condition pages the knowledge base uses, and how their text is taken from a page (used by collect_medical_data.py)."""
import re

from bs4 import BeautifulSoup

WHO = {  # slug under https://www.who.int/news-room/fact-sheets/detail/
    "cardiovascular-diseases-(cvds)", "diabetes", "hypertension", "asthma",
    "influenza-(seasonal)", "dengue-and-severe-dengue", "malaria", "tuberculosis",
    "depression", "chronic-obstructive-pulmonary-disease-(copd)", "anaemia",
    "pneumonia", "diarrhoeal-disease", "cholera", "hepatitis-b", "hiv-aids",
    "obesity-and-overweight", "epilepsy", "road-traffic-injuries", "snakebite-envenoming",
    "cancer", "typhoid", "measles", "mental-disorders", "dementia", "suicide",
}
NHS = [  # https://www.nhs.uk/conditions/<slug>/
    "heart-attack", "stroke/symptoms", "stroke/causes", "asthma/asthma-attack", "anaphylaxis", "meningitis",
    "sepsis", "appendicitis", "pneumonia", "diabetes", "high-blood-pressure-hypertension",
    "chest-pain", "fever-in-adults", "dehydration", "carbon-monoxide-poisoning", "burns-and-scalds",
    "heart-failure", "angina", "poisoning", "heat-exhaustion-heatstroke",
    "deep-vein-thrombosis-dvt", "jaundice-newborn",
    "head-injury-and-concussion", "food-poisoning", "migraine", "urinary-tract-infections-utis",
    "common-cold", "flu", "dengue", "malaria", "tuberculosis", "gastroenteritis",
    "pulmonary-embolism", "kidney-stones", "epilepsy",
    "hypoglycaemia", "bronchitis", "tonsillitis", "chickenpox",
]


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def extract(html: str, selectors: list[str]) -> tuple[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    title = clean(soup.h1.get_text()) if soup.h1 else ""
    for tag in soup(["script", "style", "nav", "footer", "header", "aside", "form", "noscript"]):
        tag.decompose()
    node = next((n for s in selectors if (n := soup.select_one(s))), soup.body)
    parts = [clean(e.get_text(" ")) for e in node.find_all(["h2", "h3", "p", "li"])]
    return title, "\n".join(p for p in parts if len(p) > 2)
