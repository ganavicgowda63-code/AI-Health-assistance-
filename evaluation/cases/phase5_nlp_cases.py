"""Hand-labelled messages for the Phase 5 NLP pipeline.

HONEST LIMITS (repeated in docs/nlp/phase5_nlp_evaluation.md)
  * One author wrote the pipeline AND these labels, and no clinician reviewed either. A match with the labels is consistency with the author's expectations, NOT accuracy. No precision, recall or F1 is
    computed from them: the set is small and single-author, so those numbers would claim more than was measured.
  * The labels were written from the task wording and from the Phase 2 vocabulary (which names exist), BEFORE the pipeline was run on this set. Smoke-test sentences used while the code was written
    overlap with some of these; the evaluation script saves the first run separately, and anything changed afterwards is listed.
  * Cases marked `gap` describe what a person would want, which the pipeline is known not to do (unsupported wording, ambiguity it cannot resolve). They are kept so the limits are visible.

Each case: text, intent, symptoms {canonical name: status}, severity, duration, body_parts, age, conditions, unmatched, requires_clarification, tags.
  status is "present", "negated", "ambiguous" or "uncertain" (hedged, still present).
  duration is the text the pipeline should report ("two days", "since yesterday").
  unmatched lists substrings of phrases the pipeline should report as not understood.
"""
from __future__ import annotations

from typing import NamedTuple


class Case(NamedTuple):
    text: str
    intent: str | None
    symptoms: dict
    severity: tuple = ()
    duration: tuple = ()
    body_parts: tuple = ()
    age: int | None = None
    conditions: tuple = ()
    unmatched: tuple = ()
    clarification: bool = False
    tags: tuple = ()
    error: str | None = None                 # expected error code for a message that cannot be processed


def C(text, intent, sym=None, sev=(), dur=(), bp=(), age=None, cond=(), unm=(), clar=False, tags=(), error=None):
    return Case(text, intent, dict(sym or {}), tuple(sev), tuple(dur), tuple(bp), age, tuple(cond), tuple(unm), clar, tuple(tags), error)


P, N, A, U = "present", "negated", "ambiguous", "uncertain"
SR, MQ, HS, EH, AP, GC, UK = "symptom_report", "medical_question", "hospital_search", "emergency_help", "appointment_request", "general_conversation", "unknown"

CASES: list[Case] = [
    # ------------------------------------------------------------------ the sentences named in the task
    C("I have a headache.", SR, {"headache": P}, bp=("head",), tags=("task", "symptom")),
    C("I have fever and cough.", SR, {"fever": P, "cough": P}, tags=("task", "symptom")),
    C("My stomach has been hurting.", SR, {"stomach pain": P}, bp=("stomach",), tags=("task", "symptom")),
    C("I am experiencing back pain.", SR, {"back pain": P}, bp=("back",), tags=("task", "symptom")),
    C("I do not have a headache.", SR, {"headache": N}, bp=("head",), tags=("task", "negation")),
    C("I have fever but no cough.", SR, {"fever": P, "cough": N}, tags=("task", "negation")),
    C("I never experienced chest pain.", SR, {"chest pain": N}, bp=("chest",), tags=("task", "negation")),
    C("I have severe headaches since yesterday.", SR, {"headache": P}, sev=("severe",), dur=("since yesterday",), bp=("head",), tags=("task", "duration", "severity")),
    C("I have had a mild fever for two days.", SR, {"mild fever": P}, sev=("mild",), dur=("two days",), tags=("task", "duration", "severity")),
    C("I have been coughing for one week.", SR, {"cough": P}, dur=("one week",), tags=("task", "duration")),
    C("What is blood pressure?", MQ, tags=("task", "intent")),
    C("I am experiencing a headache.", SR, {"headache": P}, bp=("head",), tags=("task", "intent")),
    C("Find hospitals near me.", HS, tags=("task", "intent")),
    C("I need an appointment.", AP, tags=("task", "intent")),
    C("Hello, how are you?", GC, tags=("task", "intent")),
    C("", None, error="empty", tags=("task", "invalid")),
    C("   ", None, error="empty", tags=("task", "invalid")),
    C("I have a headache and fever.", SR, {"headache": P, "fever": P}, bp=("head",), tags=("spec", "symptom")),
    C("I have severe stomach pain for two days.", SR, {"stomach pain": P}, sev=("severe",), dur=("two days",), bp=("stomach",), tags=("spec", "entity")),
    C("I am 25 years old and have a headache.", SR, {"headache": P}, bp=("head",), age=25, tags=("spec", "entity")),
    C("I never experienced fever.", SR, {"fever": N}, tags=("spec", "negation")),
    C("I am without chest pain.", SR, {"chest pain": N}, bp=("chest",), tags=("spec", "negation")),
    # ------------------------------------------------------------------ symptoms: plain, plural, several, spelling, patterns
    C("I have a sore throat and a runny nose.", SR, {"sore throat": P, "runny nose": P}, bp=("throat", "nose"), tags=("symptom",)),
    C("I feel nauseous and dizzy.", SR, {"nausea": P, "dizziness": P}, tags=("symptom", "derived")),
    C("I have been vomitting and have diarhea.", SR, {"vomiting": P, "diarrhoea": P}, tags=("symptom", "spelling")),
    C("I have joint pain and fatigue.", SR, {"joint pain": P, "fatigue": P}, bp=("joint",), tags=("symptom",)),
    C("There is pain in my chest.", SR, {"chest pain": P}, bp=("chest",), tags=("symptom", "pattern")),
    C("My legs are swollen.", SR, {"swollen legs": P}, bp=("leg",), tags=("symptom", "pattern")),
    C("My knee is sore.", SR, {"knee pain": P}, bp=("knee",), tags=("symptom", "pattern")),
    C("She has a toothache.", SR, {"toothache": P}, bp=("tooth",), tags=("symptom", "third_person")),
    C("My father has chills and a high fever.", SR, {"chills": P, "high fever": P}, tags=("symptom", "third_person")),
    C("I have a rash and itching.", SR, {"rash": P, "itching": P}, tags=("symptom",)),
    C("I have headaches, nausea and vomiting.", SR, {"headache": P, "nausea": P, "vomiting": P}, bp=("head",), tags=("symptom", "list")),
    C("Constipation and bloating since last week.", SR, {"constipation": P}, dur=("since last week",), unm=("bloating",), clar=True, tags=("symptom", "fragment")),
    C("I keep sneezing.", SR, {}, unm=("sneezing",), clar=True, tags=("symptom", "gap")),
    C("I have a wheeze and my chest is tight.", SR, {"wheezing": P}, bp=("chest",), unm=("chest is tight",), clar=True, tags=("symptom", "gap")),
    C("My eyes are red and watery.", SR, {"red eyes": P}, bp=("eye",), tags=("symptom", "gap")),
    C("I have back pain and neck pain.", SR, {"back pain": P, "neck pain": P}, bp=("back", "neck"), tags=("symptom",)),
    C("My stomach and back hurt.", SR, {"stomach pain": P, "back pain": P}, bp=("stomach", "back"), tags=("symptom", "pattern")),
    C("I have trouble sleeping.", SR, {}, unm=("trouble sleeping",), clar=True, tags=("symptom", "unsupported")),
    C("My toe hurts.", SR, {}, bp=("toe",), unm=("toe hurts",), clar=True, tags=("symptom", "unsupported")),
    C("I feel weak.", SR, {}, unm=("weak",), clar=True, tags=("symptom", "unsupported")),
    C("I am short of breath.", SR, {}, unm=("short of breath",), clar=True, tags=("symptom", "gap")),
    C("I have shortness of breath.", SR, {"shortness of breath": P}, tags=("symptom",)),
    C("I have anxiety and insomnia.", SR, {"anxiety": P, "insomnia": P}, tags=("symptom",)),
    C("Maybe I have a fever.", SR, {"fever": U}, tags=("symptom", "uncertain")),
    C("I think I have a sore throat.", SR, {"sore throat": U}, bp=("throat",), tags=("symptom", "uncertain")),
    C("I have blurry vision and dizziness.", SR, {"blurry vision": P, "dizziness": P}, tags=("symptom",)),
    C("My little brother has a stomach ache.", SR, {"stomach ache": P}, bp=("stomach",), tags=("symptom", "third_person")),
    # ------------------------------------------------------------------ negation
    C("I do not have a cough.", SR, {"cough": N}, tags=("negation",)),
    C("I don't have a fever or a cough.", SR, {"fever": N, "cough": N}, tags=("negation", "list")),
    C("No headache, fever or chills.", SR, {"headache": N, "fever": N, "chills": N}, bp=("head",), tags=("negation", "list")),
    C("I have no fever, cough and headache.", SR, {"fever": N, "cough": N, "headache": N}, bp=("head",), tags=("negation", "list")),
    C("I have no fever and cough.", SR, {"fever": N, "cough": A}, clar=True, tags=("negation", "ambiguous")),
    C("I have a cough but no fever.", SR, {"cough": P, "fever": N}, tags=("negation",)),
    C("I have a headache without nausea.", SR, {"headache": P, "nausea": N}, bp=("head",), tags=("negation",)),
    C("I do not have a fever and I have a cough.", SR, {"fever": N, "cough": P}, tags=("negation", "clause")),
    C("Neither fever nor cough.", SR, {"fever": N, "cough": N}, tags=("negation", "list")),
    C("He doesn't have a fever but she has a cough.", SR, {"fever": N, "cough": P}, tags=("negation", "third_person")),
    C("I haven't had vomiting or diarrhea.", SR, {"vomiting": N, "diarrhoea": N}, tags=("negation", "list")),
    C("There is no pain in my chest.", SR, {"chest pain": N}, bp=("chest",), tags=("negation", "pattern")),
    C("I don't know why I have a headache.", SR, {"headache": P}, bp=("head",), tags=("negation", "not_negation")),
    C("I am not sure if I have a fever.", SR, {"fever": U}, tags=("negation", "uncertain")),
    C("No, I have a headache.", SR, {"headache": P}, bp=("head",), tags=("negation", "not_negation")),
    C("I have a headache. No fever.", SR, {"headache": P, "fever": N}, bp=("head",), tags=("negation", "sentence")),
    C("I can't stop coughing.", SR, {"cough": P}, tags=("negation", "not_negation")),
    C("I have not had a headache or any vomiting.", SR, {"headache": N, "vomiting": N}, bp=("head",), tags=("negation", "list")),
    C("My mother has no chest pain.", SR, {"chest pain": N}, bp=("chest",), tags=("negation", "third_person")),
    C("I have fever and I do not have cough.", SR, {"fever": P, "cough": N}, tags=("negation", "clause")),
    C("I am not without fever.", SR, {"fever": A}, clar=True, tags=("negation", "ambiguous")),
    # ------------------------------------------------------------------ duration, severity, age, location, body parts
    C("I have a mild headache for three days.", SR, {"headache": P}, sev=("mild",), dur=("three days",), bp=("head",), tags=("entity",)),
    C("I have had a cough for a few days.", SR, {"cough": P}, dur=("a few days",), tags=("entity",)),
    C("I have had a fever since last night.", SR, {"fever": P}, dur=("since last night",), tags=("entity",)),
    C("I have a terrible headache for the past week.", SR, {"headache": P}, sev=("terrible",), dur=("the past week",), bp=("head",), tags=("entity",)),
    C("My back has hurt for 2 weeks.", SR, {"back pain": P}, dur=("2 weeks",), bp=("back",), tags=("entity",)),
    C("I had a headache two days ago.", SR, {"headache": P}, dur=("two days ago",), bp=("head",), tags=("entity",)),
    C("I have unbearable back pain.", SR, {"back pain": P}, sev=("unbearable",), bp=("back",), tags=("entity",)),
    C("It is not bad, just a slight cough.", SR, {"cough": P}, sev=("slight",), tags=("entity", "not_negation")),
    C("My 5 year old son has a fever.", SR, {"fever": P}, age=None, tags=("entity", "third_person", "age_other")),
    C("I am 40 and have chest pain.", SR, {"chest pain": P}, bp=("chest",), age=40, tags=("entity",)),
    C("I have a fever. I am 8 months old.", SR, {"fever": P}, age=None, tags=("entity", "age_months")),
    C("I have a headache and I'm 30 years old.", SR, {"headache": P}, bp=("head",), age=30, tags=("entity",)),
    C("I have a cough.", SR, {"cough": P}, age=None, tags=("entity", "no_age")),
    C("My phone number is 9876543210.", UK, clar=True, tags=("entity", "sensitive")),
    C("Find a pharmacy in Mysore.", HS, tags=("entity", "location")),
    C("Where is the nearest clinic?", HS, tags=("intent", "location")),
    C("I have a toothache and my 6 year old daughter has a cough.", SR, {"toothache": P, "cough": P}, bp=("tooth",), tags=("entity", "third_person")),
    # ------------------------------------------------------------------ intents
    C("What causes a fever?", MQ, {"fever": P}, tags=("intent",)),
    C("Tell me about diabetes.", MQ, cond=("diabetes",), tags=("intent",)),
    C("What are the symptoms of malaria?", MQ, cond=("malaria",), tags=("intent",)),
    C("How is pneumonia treated?", MQ, cond=("pneumonia",), tags=("intent",)),
    C("Is a headache serious?", MQ, {"headache": P}, bp=("head",), tags=("intent",)),
    C("Explain how digestion works.", MQ, tags=("intent",)),
    C("What is the normal range for blood sugar?", MQ, tags=("intent",)),
    C("Where can I find a pharmacy?", HS, tags=("intent",)),
    C("I am looking for a hospital in Mysore.", HS, tags=("intent", "location")),
    C("Are there any clinics nearby?", HS, tags=("intent",)),
    C("Show me the closest emergency room.", HS, tags=("intent",)),
    C("I want to book an appointment with a doctor.", AP, tags=("intent",)),
    C("Can I schedule a consultation for tomorrow?", AP, tags=("intent",)),
    C("I would like to see a cardiologist.", AP, tags=("intent",)),
    C("Call an ambulance.", EH, tags=("intent",)),
    C("I need emergency help now.", EH, tags=("intent",)),
    C("This is an emergency.", EH, tags=("intent",)),
    C("Hi there!", GC, tags=("intent",)),
    C("Thank you, bye.", GC, tags=("intent",)),
    C("Who are you?", GC, tags=("intent",)),
    C("Good morning, I have a fever.", SR, {"fever": P}, tags=("intent", "mixed")),
    C("I have a cough, can you find a hospital near me?", HS, {"cough": P}, tags=("intent", "mixed")),
    C("I have a fever. What should I do?", SR, {"fever": P}, tags=("intent", "mixed")),
    C("What is the capital of France?", UK, clar=True, tags=("intent", "unrelated")),
    C("How do I reset my password?", UK, clar=True, tags=("intent", "unrelated")),
    C("What is an emergency?", UK, clar=True, tags=("intent", "not_request")),
    C("help", UK, clar=True, tags=("intent", "ambiguous")),
    C("I need a doctor.", UK, clar=True, tags=("intent", "ambiguous")),
    C("doctor", UK, clar=True, tags=("intent", "ambiguous")),
    # ------------------------------------------------------------------ vague, unsupported, conditions, unrelated, invalid
    C("I feel unwell.", SR, {}, unm=("feel unwell",), clar=True, tags=("vague",)),
    C("Something is wrong.", SR, {}, unm=("something is wrong",), clar=True, tags=("vague",)),
    C("I have some unusual symptoms.", SR, {}, unm=("unusual symptoms",), clar=True, tags=("vague",)),
    C("I'm not feeling well.", SR, {}, unm=("not feeling well",), clar=True, tags=("vague",)),
    C("I think I have diabetes.", UK, {}, cond=("diabetes",), clar=True, tags=("condition",)),
    C("I have diabetes and a headache.", SR, {"headache": P}, cond=("diabetes",), bp=("head",), tags=("condition",)),
    C("I do not have malaria.", UK, {}, cond=("malaria",), clar=True, tags=("condition", "negation")),
    C("blah blah xyz", UK, clar=True, tags=("unrelated",)),
    C("asdfgh qwerty", UK, clar=True, tags=("unrelated",)),
    C("The weather is lovely today.", UK, clar=True, tags=("unrelated",)),
    C("12345", UK, clar=True, tags=("unrelated",)),
    C("!!!", None, error="no_text_content", tags=("invalid",)),
    C("x" * 5001, None, error="too_long", tags=("invalid",)),
    C("My zxqv hurts and glorp.", SR, {}, unm=("hurts",), clar=True, tags=("unsupported",)),
]


# ======================================================================================================================================================
# HELD-OUT SET. Written AFTER the first evaluation and AFTER every change made because of it, then run ONCE. Nothing in the pipeline was changed after seeing its result: failures here are
# reported as limitations, not fixed. (If one is ever fixed, this set stops being held out and the report must say so.) Same author as the pipeline, no clinician: still not accuracy.
# Some cases are `gap`: wording a person would expect to work that the author suspected would not.
# ======================================================================================================================================================
HELD_OUT: list[Case] = [
    C("I've had a pounding headache and a high fever since last night.", SR, {"headache": P, "high fever": P}, dur=("since last night",), bp=("head",), tags=("symptom", "duration")),
    C("My daughter has a sore throat and a cough.", SR, {"sore throat": P, "cough": P}, bp=("throat",), tags=("symptom", "third_person")),
    C("No vomiting or diarrhoea, just nausea.", SR, {"vomiting": N, "diarrhoea": N, "nausea": P}, tags=("negation", "gap")),
    C("I feel dizzy when I stand up.", SR, {"dizziness": P}, tags=("symptom",)),
    C("He has had a cough for about two weeks.", SR, {"cough": P}, dur=("about two weeks",), tags=("duration", "gap")),
    C("I have been having chest pain and shortness of breath for 3 days.", SR, {"chest pain": P, "shortness of breath": P}, dur=("3 days",), bp=("chest",), tags=("symptom", "duration")),
    C("There's no fever, but my head hurts.", SR, {"fever": N, "headache": P}, bp=("head",), tags=("negation", "pattern")),
    C("I have never had back pain.", SR, {"back pain": N}, bp=("back",), tags=("negation",)),
    C("My knees hurt and my ankles are swollen.", SR, {"knee pain": P, "swelling": P}, bp=("knee", "ankle"), tags=("symptom", "pattern")),
    C("I am a 30 year old woman with a migraine.", SR, {"migraine": P}, age=30, tags=("entity", "age")),
    C("Do I have a fever?", MQ, {"fever": P}, tags=("intent",)),
    C("Can you tell me what causes migraines?", MQ, {"migraine": P}, tags=("intent",)),
    C("I would like to schedule a check up.", AP, tags=("intent",)),
    C("Is there a hospital close to my home?", HS, tags=("intent",)),
    C("Send an ambulance to my address.", EH, tags=("intent",)),
    C("Good evening!", GC, tags=("intent",)),
    C("Thanks for your help.", GC, tags=("intent",)),
    C("Can you recommend a good pharmacy in Bangalore?", HS, tags=("intent", "location")),
    C("What are the side effects of ibuprofen?", MQ, tags=("intent",)),
    C("Why is my urine dark?", MQ, {"dark urine": P}, tags=("intent", "gap")),
    C("I have dark urine and yellowish skin.", SR, {"dark urine": P, "yellowish skin": P}, tags=("symptom",)),
    C("My toddler has a rash and a fever.", SR, {"rash": P, "fever": P}, tags=("symptom", "third_person")),
    C("I have itching all over.", SR, {"itching": P}, tags=("symptom",)),
    C("I feel a burning sensation when I pee.", SR, {}, unm=("burning sensation",), clar=True, tags=("symptom", "unsupported")),
    C("What is the best exercise for lower back pain?", MQ, {"back pain": P}, bp=("back",), tags=("intent",)),
    C("I am worried about my heart.", UK, clar=True, tags=("intent", "ambiguous")),
    C("I get headaches after eating.", SR, {"headache": P}, bp=("head",), tags=("symptom",)),
    C("I have a fever and I feel like vomiting.", SR, {"fever": P, "vomiting": P}, tags=("symptom",)),
    C("It hurts when I breathe.", SR, {}, unm=("hurts",), clar=True, tags=("symptom", "unsupported")),
    C("My wife has a sprain.", SR, {"sprain": P}, tags=("symptom", "third_person")),
    C("I have been feeling very tired and weak.", SR, {}, unm=("tired", "weak"), clar=True, tags=("symptom", "unsupported")),
    C("Please book me an appointment with a dentist.", AP, tags=("intent",)),
    C("My vision is blurry.", SR, {"blurry vision": P}, tags=("symptom", "gap")),
    C("Are there any 24 hour clinics near me?", HS, tags=("intent",)),
    C("I need medical help immediately.", EH, tags=("intent",)),
    C("What is the difference between a cold and the flu?", MQ, tags=("intent",)),
    C("Is it safe to take paracetamol with food?", MQ, tags=("intent",)),
    C("I have a headache, no nausea, no vomiting.", SR, {"headache": P, "nausea": N, "vomiting": N}, bp=("head",), tags=("negation", "list")),
    C("I woke up with a sore throat and no voice.", SR, {"sore throat": P}, bp=("throat",), tags=("symptom",)),
    C("My son is 8 years old and has a cough.", SR, {"cough": P}, tags=("entity", "age_other")),
    C("I am 70 years old with joint pain.", SR, {"joint pain": P}, bp=("joint",), age=70, tags=("entity",)),
    C("Do you know how to treat a burn?", MQ, tags=("intent",)),
    C("I'm having trouble breathing.", SR, {}, unm=("trouble breathing",), clar=True, tags=("symptom", "unsupported")),
    C("No chest pain.", SR, {"chest pain": N}, bp=("chest",), tags=("negation",)),
]
