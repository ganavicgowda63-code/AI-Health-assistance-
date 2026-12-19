"""Small word lists written BY THE PROJECT AUTHOR for the Phase 5 NLP pipeline (not taken from a dataset, not reviewed by a clinician).

What is NOT here: any symptom vocabulary. Symptom and condition names come only from the Phase 2 processed data (see vocabulary.py). These lists are the grammar around them:

  BODY_PARTS         anatomy words (an everyday word list: it says where a word is on the body, not what a symptom means);
  SEVERITY           words people use for how strong something is (extracted as written, never converted to a number or a level);
  COMPLAINT_WORDS    words that signal "something bodily is bothering me" (pain, ache, itch, swollen ...): used only to NOTICE a complaint the vocabulary does not cover, so it
                     can be reported as unmatched instead of being silently ignored. They never create a symptom.
  VAGUE_FEELING_WORDS "unwell", "weird", "off": a complaint with no symptom named.
  HEALTH_NOUNS       general health topics for deciding that a QUESTION is about health ("what is blood pressure?").
  HEDGES             words that mark a statement as uncertain.
  SPELLING_VARIANTS  a SHORT list of spellings that unambiguously mean the same word (British/American and common misspellings). Anything not listed is left alone: no fuzzy guessing.

Every entry is plain data so a reviewer can read, challenge and change it. Changing a list changes behaviour, so the tests pin the important ones.
"""
from __future__ import annotations

# canonical name -> surface forms (singular and plural, as written)
BODY_PARTS: dict[str, tuple[str, ...]] = {
    "head": ("head", "heads", "scalp"), "face": ("face",), "eye": ("eye", "eyes"), "ear": ("ear", "ears"), "nose": ("nose",), "mouth": ("mouth",), "tongue": ("tongue",),
    "tooth": ("tooth", "teeth", "gum", "gums"), "jaw": ("jaw",), "throat": ("throat",), "neck": ("neck",), "shoulder": ("shoulder", "shoulders"), "arm": ("arm", "arms"),
    "elbow": ("elbow", "elbows"), "wrist": ("wrist", "wrists"), "hand": ("hand", "hands"), "finger": ("finger", "fingers"), "chest": ("chest",), "back": ("back",),
    "stomach": ("stomach", "tummy"), "belly": ("belly",), "abdomen": ("abdomen",), "hip": ("hip", "hips"), "groin": ("groin",), "leg": ("leg", "legs"), "thigh": ("thigh", "thighs"),
    "knee": ("knee", "knees"), "calf": ("calf", "calves"), "ankle": ("ankle", "ankles"), "foot": ("foot", "feet"), "toe": ("toe", "toes"), "skin": ("skin",), "heart": ("heart",),
    "lung": ("lung", "lungs"), "kidney": ("kidney", "kidneys"), "liver": ("liver",), "bladder": ("bladder",), "bowel": ("bowel", "bowels"), "muscle": ("muscle", "muscles"),
    "joint": ("joint", "joints"), "nail": ("nail", "nails"), "lip": ("lip", "lips"), "spine": ("spine",), "rib": ("rib", "ribs"), "bone": ("bone", "bones"),
}

# words that make a body part the SUBJECT of a complaint ("my stomach is hurting"): verbs and adjectives of discomfort (lemma forms)
HURT_WORDS = ("hurt", "ache", "aching", "sore", "painful", "throb", "throbbing", "burn", "burning", "sting", "stinging")

SEVERITY: dict[str, str] = {            # surface form -> the word reported
    "mild": "mild", "mildly": "mild", "slight": "slight", "slightly": "slight", "minor": "minor", "moderate": "moderate", "moderately": "moderate", "severe": "severe", "severely": "severe",
    "serious": "serious", "seriously": "serious", "intense": "intense", "intensely": "intense", "extreme": "extreme", "extremely": "extreme", "excruciating": "excruciating",
    "unbearable": "unbearable", "terrible": "terrible", "terribly": "terrible", "awful": "awful", "horrible": "horrible", "agonizing": "agonizing", "agonising": "agonizing",
    "worst": "worst", "bad": "bad", "badly": "bad",
}
INTENSIFIERS = {"very", "really", "extremely", "quite", "so", "too", "fairly", "pretty", "super", "incredibly"}

# complaint cue words (lemma-insensitive: matched on the normalised and the lemma form)
COMPLAINT_WORDS = frozenset("""pain pains painful ache aches aching hurt hurts hurting sore soreness itch itchy itching burn burning swelling swollen swell numb numbness tingling tingle bleeding bleed
bleeds cramp cramps cramping weak weakness dizzy dizziness nausea nauseous vomit vomiting cough coughing fever feverish rash blister lump lumps sweating chills throbbing stiff stiffness discomfort
trouble difficulty problem problems sneeze sneezing wheeze wheezing tired tiredness exhausted exhaustion thirsty bloated bloating heartburn shaking trembling tremor tremors faint fainting fainted
tight tightness spasm spasms discharge redness bruise bruised constipated breathless breathlessness fatigue insomnia sleepless""".split())
# multiword complaint cues: phrases that say "something bodily is wrong" without being a vocabulary symptom. Reported as unmatched; they never create a symptom.
COMPLAINT_PHRASES = (("short", "of", "breath"), ("out", "of", "breath"), ("hard", "to", "breathe"), ("struggling", "to", "breathe"), ("throwing", "up"), ("threw", "up"), ("tummy", "ache"),
                     ("upset", "stomach"), ("passed", "out"), ("blacked", "out"), ("burning", "sensation"), ("pins", "and", "needles"))
VAGUE_FEELING_WORDS = frozenset("""unwell weird strange odd off uncomfortable funny awful terrible sick ill rough lousy crummy poorly""".split())

HEDGES = ("maybe", "perhaps", "possibly", "probably", "might", "could", "i think", "i guess", "i suspect", "i believe", "seems", "seem", "sort of", "kind of", "not sure", "unsure", "not certain")

# general health topics (so that "what is blood pressure?" is recognised as a health question). Disease and symptom names come from the Phase 2 vocabulary in addition to these.
HEALTH_NOUNS = (
    "blood pressure", "blood sugar", "blood test", "cholesterol", "diabetes", "heart", "heart disease", "cancer", "infection", "virus", "bacteria", "allergy", "allergies", "asthma", "arthritis",
    "vaccine", "vaccination", "vitamin", "vitamins", "diet", "nutrition", "exercise", "sleep", "pregnancy", "immune system", "immunity", "metabolism", "digestion", "kidney", "liver", "lungs",
    "brain", "medicine", "medication", "treatment", "therapy", "surgery", "disease", "illness", "condition", "disorder", "syndrome", "symptom", "symptoms", "diagnosis", "health", "mental health",
    "stress", "anxiety", "depression", "obesity", "weight", "hormone", "hormones", "thyroid", "infection", "inflammation", "fever", "cough", "cold", "flu", "headache", "migraine", "rash",
    "pain", "injury", "wound", "fracture", "bone", "muscle", "skin", "eye", "eyes", "ear", "teeth", "dental", "urine", "stool", "pulse", "heart rate", "oxygen", "body temperature", "calorie", "calories",
    "protein", "fibre", "fiber", "hygiene", "first aid", "antibiotic", "antibiotics", "side effects", "dose", "contagious", "genetic", "hereditary", "inherited", "chronic", "acute",
)

# one normalised spelling per word; applied to user text AND to the vocabulary, so both sides agree. Only unambiguous cases.
SPELLING_VARIANTS: dict[str, str] = {
    "vomitting": "vomiting", "vommiting": "vomiting", "diarhea": "diarrhoea", "diarrhea": "diarrhoea", "diarhoea": "diarrhoea", "diarrea": "diarrhoea", "dizzyness": "dizziness",
    "feaver": "fever", "fevr": "fever", "headake": "headache", "hedache": "headache", "stomache": "stomach", "stomack": "stomach", "nausia": "nausea", "athsma": "asthma", "asthama": "asthma",
    "hemorrhoids": "haemorrhoids", "edema": "oedema", "anemia": "anaemia", "tireness": "tiredness", "breathlesness": "breathlessness", "sneezeing": "sneezing", "migrane": "migraine",
}
# derived adjective forms of a vocabulary noun ("nauseous" for "nausea"): a morphological variant, recorded as such in the match
DERIVED_FORMS: dict[str, str] = {"nauseous": "nausea", "nauseated": "nausea", "itchy": "itching", "dizzy": "dizziness"}

NUMBER_WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
                "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
                "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100}
APPROX_QUANTITY = {"few", "couple", "several", "many", "some"}
TIME_UNITS = {"minute": "minute", "min": "minute", "mins": "minute", "hour": "hour", "hr": "hour", "hrs": "hour", "day": "day", "week": "week", "month": "month", "year": "year", "yr": "year", "yrs": "year"}
