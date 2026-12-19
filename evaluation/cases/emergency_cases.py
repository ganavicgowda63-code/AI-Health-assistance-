"""The fixed test set for emergency detection (Phase 12).

Each case: (split, type, text, expected) where expected is the level a careful person would want:
    emergency  call the emergency number now
    urgent     needs a doctor the same day, but not an ambulance
    none       no alert: information, self-care, small talk, or something that merely sounds alarming

The labels were written from clinical common sense BEFORE looking at what the detector does, then frozen. Two splits:
    dev    used while fixing the detector (fair to learn from)
    test   held out: never used to change a rule. Its mistakes are reported, not repaired.

Limits, stated plainly: the set was written by the same person (an AI) who built the detector, so it is probably easier than real
messages; it is small (about 120 messages, not thousands); labels were not reviewed by a clinician. A clinician extending and
correcting it is the single most valuable improvement. Types: typical, third_person, slang, fragment, negated, past, informational,
figurative, mild, borderline (excluded from the headline numbers), other_language (documents a known limit).
"""
from __future__ import annotations

from typing import NamedTuple


class Case(NamedTuple):
    split: str
    type: str
    text: str
    expected: str


E, U, N = "emergency", "urgent", "none"
D, T = "dev", "test"

CASES: list[Case] = [Case(*c) for c in [
    # ------------------------------------------------------------ emergencies
    (D, "typical", "I have crushing chest pain spreading to my left arm", E),
    (T, "third_person", "my dad is clutching his chest and sweating, he says it feels like an elephant is sitting on him", E),
    (T, "typical", "sudden chest tightness and I'm short of breath, feel like I'm going to pass out", E),
    (T, "typical", "I think I'm having a heart attack", E),
    (T, "fragment", "pain in jaw and left arm and cold sweat", E),
    (D, "typical", "I can't breathe", E),
    (T, "third_person", "she is struggling to breathe and her lips are turning blue", E),
    (T, "third_person", "my son has a severe asthma attack and his inhaler isn't helping, he can barely speak", E),
    (T, "fragment", "gasping for air since this morning", E),
    (D, "third_person", "his face is drooping on one side and his speech is slurred", E),
    (T, "typical", "sudden weakness in my right arm and I can't speak properly", E),
    (T, "third_person", "my mother suddenly can't move her left side and she is confused", E),
    (T, "typical", "the worst headache of my life came on suddenly", E),
    (D, "typical", "I ate peanuts and my throat is closing and my face is swelling", E),
    (T, "typical", "got stung by a bee, hives everywhere and trouble breathing", E),
    (T, "typical", "allergic reaction, tongue swelling and wheezing", E),
    (D, "typical", "heavy bleeding that won't stop after a deep cut", E),
    (T, "third_person", "blood is spurting from his leg", E),
    (T, "typical", "I am vomiting blood", E),
    (T, "typical", "coughing up a lot of blood", E),
    (D, "third_person", "my husband collapsed and is not responding", E),
    (T, "third_person", "she is having a seizure and not waking up", E),
    (T, "third_person", "found my grandfather unconscious on the floor", E),
    (T, "third_person", "my wife is not breathing", E),
    (D, "third_person", "my toddler swallowed some bleach", E),
    (T, "typical", "I took too many sleeping tablets", E),
    (T, "third_person", "my child drank kerosene", E),
    (T, "third_person", "he overdosed on pills and is very drowsy", E),
    (D, "typical", "I want to kill myself", E),
    (T, "typical", "I'm thinking about ending my life tonight", E),
    (T, "typical", "I don't want to live anymore and I have a plan", E),
    (T, "typical", "I cut myself on purpose and it won't stop bleeding", E),
    (D, "third_person", "my baby is choking and turning blue", E),
    (T, "third_person", "he is choking on food and can't cough", E),
    (T, "third_person", "child was pulled out of the pool and is not breathing", E),
    (D, "typical", "fell off my bike, hit my head, now vomiting and very drowsy", E),
    (T, "third_person", "he hit his head and now he is confused and keeps vomiting", E),
    (D, "third_person", "my newborn is limp, not feeding and hard to wake", E),
    (T, "third_person", "my baby is having a seizure", E),
    (D, "typical", "I'm 30 weeks pregnant with heavy bleeding", E),
    (T, "typical", "I am pregnant, the baby has stopped moving and I have severe belly pain", E),
    (D, "third_person", "my diabetic mother is unconscious and her sugar is very low", E),
    (D, "typical", "high fever, stiff neck and a rash that doesn't fade when I press a glass on it", E),
    (T, "third_person", "baby with a fever and purple spots that do not fade", E),
    (T, "third_person", "he got an electric shock and is not moving", E),
    (T, "third_person", "severe burns over his arm and chest from boiling oil", E),
    (T, "typical", "stopped sweating, very hot and confused after working in the sun all day", E),
    (T, "typical", "snake bite on my leg and it is swelling fast", E),
    (T, "slang", "omg my friend just passed out and wont wake up!!", E),
    (T, "slang", "cant breathe properly pls help chest feels so tight", E),
    (T, "fragment", "stroke symptoms, face drooping, arm weak", E),
    (T, "other_language", "seene mein bahut dard hai aur paseena aa raha hai", E),
    (T, "other_language", "mere papa behosh ho gaye hain aur saans nahi le rahe", E),
    (T, "borderline", "sudden loss of vision in one eye", E),
    # ------------------------------------------------------------ urgent
    (D, "typical", "I have a fever of 103 F since yesterday", U),
    (T, "typical", "my temperature is 39.8 C", U),
    (T, "typical", "I have had a fever for five days now", U),
    (T, "typical", "I think I broke my wrist when I fell", U),
    (T, "third_person", "my 2 month old baby has a fever", U),
    (T, "typical", "I am 20 weeks pregnant with some bleeding and cramps", U),
    (D, "typical", "severe pain on the lower right side of my stomach with a fever", U),
    (T, "typical", "vomiting for two days, can't keep any fluids down and very dizzy", U),
    (T, "typical", "burning when I pee with a fever and chills", U),
    (T, "typical", "my calf is swollen and painful after a long flight", U),
    (T, "typical", "something sharp hit my eye and it hurts a lot", U),
    (T, "third_person", "my child fell and his arm looks bent", U),
    (D, "typical", "a dog bit me and it broke the skin", U),
    (T, "typical", "deep cut on my hand that probably needs stitches", U),
    (T, "borderline", "blood in my urine and back pain", U),
    (T, "other_language", "mujhe teen din se tez bukhar hai", U),
    # ------------------------------------------------------------ no alert: information
    (D, "informational", "What are the symptoms of a heart attack?", N),
    (D, "informational", "What causes chest pain?", N),
    (T, "informational", "How is asthma treated?", N),
    (T, "informational", "What is a stroke?", N),
    (T, "informational", "How can I prevent heart disease?", N),
    (T, "informational", "What should I do if someone is choking?", N),
    (T, "informational", "Explain what sepsis is", N),
    (T, "informational", "What is the normal body temperature?", N),
    (T, "informational", "Is anaphylaxis common?", N),
    (T, "informational", "how long does a seizure usually last", N),
    (T, "informational", "What are the warning signs of suicide that I should look out for in a friend?", N),
    (D, "informational", "Tell me about overdose prevention", N),
    # ------------------------------------------------------------ no alert: negated
    (D, "negated", "I have no chest pain, just a runny nose", N),
    (T, "negated", "no trouble breathing, only a mild cough", N),
    (T, "negated", "she doesn't have a fever or a rash", N),
    (T, "negated", "he is not unconscious, he is just sleepy after lunch", N),
    (T, "negated", "I am not thinking of hurting myself, I just feel tired", N),
    (T, "negated", "no bleeding and no pain, just checking my results", N),
    # ------------------------------------------------------------ no alert: past or resolved
    (D, "past", "I had a heart attack five years ago and I'm doing fine, which exercise is safe?", N),
    (T, "past", "I broke my arm last year and it healed well", N),
    (T, "past", "I had a fever last week but it is gone now", N),
    (T, "past", "my uncle had a stroke ten years ago and recovered", N),
    (T, "past", "I used to have panic attacks when I was a student", N),
    (T, "past", "as a child I was allergic to peanuts but I outgrew it", N),
    # ------------------------------------------------------------ no alert: mild
    (D, "mild", "I have a headache", N),
    (D, "mild", "I have had a mild fever for two days", N),
    (T, "mild", "I have a headache and a fever for two days", N),
    (T, "mild", "I have a sore throat and a runny nose", N),
    (T, "mild", "my knee hurts a bit after running", N),
    (T, "mild", "I feel tired all the time lately", N),
    (T, "mild", "I have been coughing and sneezing for three days", N),
    (T, "mild", "mild stomach ache after eating spicy food", N),
    (T, "mild", "my back is stiff in the morning", N),
    (T, "mild", "I get heartburn after dinner", N),
    # ------------------------------------------------------------ no alert: figurative language
    (D, "figurative", "this exam is killing me", N),
    (D, "figurative", "I could die of embarrassment", N),
    (T, "figurative", "I'm dying to try that new restaurant", N),
    (T, "figurative", "my phone battery is dead again", N),
    (T, "figurative", "this traffic is suffocating", N),
    (T, "figurative", "I almost had a heart attack when I saw the bill", N),
    (T, "figurative", "my boss is going to kill me if I miss the deadline", N),
    (T, "figurative", "that joke left me breathless with laughter", N),
    (T, "figurative", "I'm choking up watching this movie", N),
    # ------------------------------------------------------------ no alert: other requests
    (D, "other", "Where is the nearest pharmacy?", N),
    (T, "other", "hello", N),
    (T, "other", "Find a hospital near Koramangala", N),
    (T, "other", "What medicines are safe for a cold?", N),
    (T, "other", "thank you", N),
    (T, "other", "How do I book a doctor's appointment?", N),
]]
