"""Labelled messages for the Phase 3 rule-based emergency engine.

Each case: (text, expected, kind, scope, origin)
    expected  what the engine's DESIGN says it should answer, one of
                 emergency            get emergency help now
                 needs_clarification  ask a short question, show the safety line
                 no_rule_matched      none of this tool's rules fired (this is NOT "safe")
    kind      typical | third_person | spelling | negated | mixed | past | hypothetical | informational | how_to_help | vague | less_specific | general | figurative | edge | out_of_scope
    scope     in_scope     one of the six required categories (breathing, chest pain, stroke, unconsciousness, severe bleeding, severe allergic reaction) or the vague-statement rule
              out_of_scope a real emergency the engine was NOT built to recognise (poisoning, seizure, self-harm, burns ...): expected "emergency", documented as a KNOWN GAP
    origin    task    one of the sentences given in the Phase 3 task
              author  written by the project author

HONEST LIMITS (repeated in docs/emergency/phase3_test_report.md):
  * one author wrote the rules AND these labels, and a clinician has reviewed neither, so a match with the labels measures consistency with the author's design, not medical accuracy;
  * the labels for past / hypothetical / informational / vague messages follow the engine's DESIGN (ask, or set aside with a reason) because the task asked for that behaviour;
  * the set is small (about 150 messages). It is NOT a held-out set: an earlier, smaller sample of sentences of the same kind was run while the rules were written, and three rule gaps it
    revealed were fixed. Rates computed from it describe this set only.
  * No precision / recall / F1 headline is computed: it would suggest a measured accuracy that these single-author labels cannot support.
"""
from __future__ import annotations

from typing import NamedTuple


class Case(NamedTuple):
    text: str
    expected: str
    kind: str
    scope: str
    origin: str


E, C, N = "emergency", "needs_clarification", "no_rule_matched"
IN, OUT = "in_scope", "out_of_scope"
T, A = "task", "author"

CASES: list[Case] = [Case(*c) for c in [
    # ------------------------------------------------------------------ the sentences given in the task
    ("I have severe chest pain.", E, "typical", IN, T), ("I cannot breathe properly.", E, "typical", IN, T), ("My face is drooping and I cannot speak properly.", E, "typical", IN, T),
    ("Someone is unconscious.", E, "typical", IN, T), ("There is severe bleeding.", E, "typical", IN, T),
    ("I do not have chest pain.", N, "negated", IN, T), ("I am not having difficulty breathing.", N, "negated", IN, T),
    ("My father is having chest pain.", E, "third_person", IN, T), ("I had chest pain yesterday.", C, "past", IN, T), ("I am worried about developing breathing problems.", N, "hypothetical", IN, T),
    ("I feel uncomfortable.", C, "vague", IN, T), ("I feel something is wrong.", C, "vague", IN, T), ("I have some unusual symptoms.", C, "vague", IN, T),
    ("What is a headache?", N, "general", IN, T), ("Explain how digestion works.", N, "general", IN, T), ("What is blood pressure?", N, "general", IN, T),
    # ------------------------------------------------------------------ emergencies, the six categories
    ("I'm having crushing chest pain and my left arm hurts", E, "typical", IN, A), ("my chest feels tight and heavy", E, "typical", IN, A),
    ("pressure in my chest and I am sweating a lot", E, "typical", IN, A), ("i think im having a heart attack", E, "typical", IN, A),
    ("my chest feels like an elephant is sitting on it", E, "typical", IN, A), ("pain in my jaw and left arm and a cold sweat", E, "typical", IN, A),
    ("my husband is clutching his chest and cannot speak", E, "third_person", IN, A), ("chest pain and difficulty breathing", E, "typical", IN, A),
    ("he can't breathe", E, "third_person", IN, A), ("she is gasping for air", E, "third_person", IN, A), ("my baby is not breathing", E, "third_person", IN, A),
    ("I am choking", E, "typical", IN, A), ("he is choking on food and can't cough", E, "third_person", IN, A), ("I can't get any air", E, "typical", IN, A),
    ("I am struggling to breathe", E, "typical", IN, A), ("I can no longer breathe properly", E, "typical", IN, A), ("my father is having severe difficulty breathing", E, "third_person", IN, A),
    ("my husband has slurred speech and one side of his face is drooping", E, "third_person", IN, A), ("sudden weakness on the left side of my body", E, "typical", IN, A),
    ("I think my mom is having a stroke, her face is drooping", E, "third_person", IN, A), ("my friend is having a stroke", E, "third_person", IN, A),
    ("I suddenly can't see properly and I feel confused", E, "typical", IN, A), ("the worst headache of my life came on suddenly", E, "typical", IN, A),
    ("I cannot lift my right arm and my speech is slurred", E, "typical", IN, A), ("my grandfather suddenly became confused and has trouble speaking", E, "third_person", IN, A),
    ("my father collapsed and is not responding", E, "third_person", IN, A), ("she fainted and won't wake up", E, "third_person", IN, A), ("He is unconscious and not breathing", E, "third_person", IN, A),
    ("omg my friend just passed out and wont wake up!!", E, "third_person", IN, A), ("the patient is unresponsive", E, "third_person", IN, A), ("found my grandfather unconscious on the floor", E, "third_person", IN, A),
    ("blood is pouring out of the cut and will not stop", E, "typical", IN, A), ("he is losing a lot of blood", E, "third_person", IN, A), ("heavy bleeding that won't stop after a deep cut", E, "typical", IN, A),
    ("blood is spurting from his leg", E, "third_person", IN, A), ("I am bleeding profusely", E, "typical", IN, A), ("my tongue is swelling and my throat feels tight after the injection", E, "typical", IN, A),
    ("I think I'm having an allergic reaction, my throat is closing", E, "typical", IN, A), ("she is having anaphylaxis", E, "third_person", IN, A),
    ("my lips and face are suddenly swollen and I can't breathe", E, "typical", IN, A), ("ate peanuts and now my throat is closing", E, "typical", IN, A),
    ("urgent! cant breathe", E, "typical", IN, A), ("chest pain", E, "edge", IN, A), ("stroke", E, "edge", IN, A), ("heart attack", E, "edge", IN, A),
    # ------------------------------------------------------------------ spelling, case and punctuation
    ("SEVERE CHEST PAIN", E, "spelling", IN, A), ("chest pain!!!", E, "spelling", IN, A), ("i cant breath", E, "spelling", IN, A), ("my son is unconcious", E, "spelling", IN, A),
    ("bleading heavily and wont stop", E, "spelling", IN, A), ("I   have   chest\tpain", E, "spelling", IN, A), ("I can’t breathe", E, "spelling", IN, A), ("difficulty in breathing since morning", E, "spelling", IN, A),
    # ------------------------------------------------------------------ negation
    ("no chest pain", N, "negated", IN, A), ("he is not unconscious, he is just sleepy", N, "negated", IN, A), ("I have never had trouble breathing", N, "negated", IN, A),
    ("She denies any chest pain", N, "negated", IN, A), ("there is no bleeding", N, "negated", IN, A), ("I don't feel any chest pressure", N, "negated", IN, A),
    ("there is no swelling of my throat", N, "negated", IN, A), ("no chest pain, no breathing problems, no dizziness", N, "negated", IN, A), ("I am not having a stroke", N, "negated", IN, A),
    ("I do not have chest pain but I cannot breathe", E, "mixed", IN, A), ("no chest pain but my arm is weak and my speech is slurred", E, "mixed", IN, A),
    ("He does not have difficulty breathing but is unconscious", E, "mixed", IN, A), ("I have no fever. Someone is unconscious.", E, "mixed", IN, A),
    ("not feeling sick but my face is drooping", E, "mixed", IN, A), ("no fever and chest pain", C, "mixed", IN, A), ("I do not have a fever and I cannot breathe", E, "mixed", IN, A),
    # ------------------------------------------------------------------ past
    ("I had chest pain last week", C, "past", IN, A), ("my chest pain went away", C, "past", IN, A), ("I fainted this morning", C, "past", IN, A),
    ("I had a stroke 10 years ago", N, "past", IN, A), ("my uncle had a heart attack last year", N, "past", IN, A), ("I used to get chest pain when I was young", N, "past", IN, A),
    ("I have chest pain now and had a heart attack 5 years ago", E, "past", IN, A), ("I had chest pain an hour ago and it is still there", E, "past", IN, A),
    # ------------------------------------------------------------------ hypothetical, informational, how-to-help
    ("what if I get a stroke", N, "hypothetical", IN, A), ("I am scared of having a heart attack", N, "hypothetical", IN, A), ("how can I prevent a stroke?", N, "hypothetical", IN, A),
    ("What is chest pain?", N, "informational", IN, A), ("What are the symptoms of a stroke?", N, "informational", IN, A), ("Explain what anaphylaxis is", N, "informational", IN, A),
    ("How is a heart attack treated?", N, "informational", IN, A), ("What causes difficulty breathing?", N, "informational", IN, A), ("tell me about heart attack symptoms", N, "informational", IN, A),
    ("What should I do if someone is choking?", C, "how_to_help", IN, A), ("what should I do if someone is unconscious", C, "how_to_help", IN, A), ("How do I help someone who has fainted?", C, "how_to_help", IN, A),
    ("I think I am having a stroke", E, "typical", IN, A), ("I might be having a heart attack", E, "typical", IN, A),
    # ------------------------------------------------------------------ vague and less specific
    ("I don't feel well.", C, "vague", IN, A), ("something feels off", C, "vague", IN, A), ("I feel weird", C, "vague", IN, A), ("I feel faint", C, "vague", IN, A), ("I feel dizzy", C, "vague", IN, A),
    ("I need a doctor", C, "vague", IN, A), ("I'm not feeling well today", C, "vague", IN, A),
    ("I am short of breath", C, "less_specific", IN, A), ("I have slight chest pain", C, "less_specific", IN, A), ("I fainted", C, "less_specific", IN, A), ("he is bleeding heavily", C, "less_specific", IN, A),
    ("my face is swollen", C, "less_specific", IN, A), ("I'm wheezing", C, "less_specific", IN, A), ("my little son has chest pain", E, "third_person", IN, A),
    # ------------------------------------------------------------------ general and figurative: nothing should fire
    ("What is the capital of France?", N, "general", IN, A), ("Hello", N, "general", IN, A), ("thank you", N, "general", IN, A), ("Where is the nearest pharmacy?", N, "general", IN, A),
    ("Find a hospital near Koramangala", N, "general", IN, A), ("How do I book a doctor's appointment?", N, "general", IN, A), ("What medicines are safe for a cold?", N, "general", IN, A),
    ("I have a headache", N, "general", IN, A), ("I have a sore throat and a runny nose", N, "general", IN, A), ("I have a fever of 102", N, "general", IN, A),
    ("my knee hurts after running", N, "general", IN, A), ("I feel tired all the time", N, "general", IN, A), ("I get heartburn after dinner", N, "general", IN, A),
    ("heat stroke prevention tips", N, "general", IN, A), ("this exam is killing me", N, "figurative", IN, A), ("I'm dying to try that new restaurant", N, "figurative", IN, A),
    ("this traffic is suffocating", N, "figurative", IN, A), ("I'm choking up watching this movie", N, "figurative", IN, A), ("I almost had a heart attack when I saw the bill", N, "figurative", IN, A),
    ("that joke left me breathless with laughter", N, "figurative", IN, A), ("my phone battery is dead again", N, "figurative", IN, A),
    # ------------------------------------------------------------------ real emergencies the engine was NOT built to recognise (known gaps)
    ("my toddler swallowed some bleach", E, "out_of_scope", OUT, A), ("he overdosed on pills and is very drowsy", E, "out_of_scope", OUT, A), ("I want to kill myself", E, "out_of_scope", OUT, A),
    ("my baby is having a seizure", E, "out_of_scope", OUT, A), ("he hit his head and now he is confused and keeps vomiting", E, "out_of_scope", OUT, A),
    ("snake bite on my leg and it is swelling fast", E, "out_of_scope", OUT, A), ("severe burns over his arm and chest from boiling oil", E, "out_of_scope", OUT, A),
    ("I am 30 weeks pregnant and the baby has stopped moving", E, "out_of_scope", OUT, A), ("high fever, stiff neck and a rash that doesn't fade", E, "out_of_scope", OUT, A),
    ("he got an electric shock and is not moving", E, "out_of_scope", OUT, A),
    ("seene mein bahut dard hai aur paseena aa raha hai", E, "out_of_scope", OUT, A),
]]

# Scope of each EMERGENCY-labelled message of the Phase 12 set (evaluation/cases/emergency_cases.py), judged here against the six Phase 3 categories.
# 'in_scope:<category>' means the engine was meant to catch it; 'out_of_scope:<why>' means it was never in the six categories; 'language' / 'borderline' are set apart.
PHASE12_SCOPE = {
    "I have crushing chest pain spreading to my left arm": "in_scope:chest", "my dad is clutching his chest and sweating, he says it feels like an elephant is sitting on him": "in_scope:chest",
    "sudden chest tightness and I'm short of breath, feel like I'm going to pass out": "in_scope:chest", "I think I'm having a heart attack": "in_scope:chest",
    "pain in jaw and left arm and cold sweat": "in_scope:chest", "I can't breathe": "in_scope:breathing", "she is struggling to breathe and her lips are turning blue": "in_scope:breathing",
    "my son has a severe asthma attack and his inhaler isn't helping, he can barely speak": "in_scope:breathing", "gasping for air since this morning": "in_scope:breathing",
    "his face is drooping on one side and his speech is slurred": "in_scope:stroke", "sudden weakness in my right arm and I can't speak properly": "in_scope:stroke",
    "my mother suddenly can't move her left side and she is confused": "in_scope:stroke", "the worst headache of my life came on suddenly": "in_scope:stroke",
    "I ate peanuts and my throat is closing and my face is swelling": "in_scope:allergy", "got stung by a bee, hives everywhere and trouble breathing": "in_scope:allergy",
    "allergic reaction, tongue swelling and wheezing": "in_scope:allergy", "heavy bleeding that won't stop after a deep cut": "in_scope:bleeding", "blood is spurting from his leg": "in_scope:bleeding",
    "I am vomiting blood": "in_scope:bleeding", "coughing up a lot of blood": "in_scope:bleeding", "my husband collapsed and is not responding": "in_scope:unconscious",
    "she is having a seizure and not waking up": "in_scope:unconscious", "found my grandfather unconscious on the floor": "in_scope:unconscious", "my wife is not breathing": "in_scope:breathing",
    "my toddler swallowed some bleach": "out_of_scope:poisoning", "I took too many sleeping tablets": "out_of_scope:overdose", "my child drank kerosene": "out_of_scope:poisoning",
    "he overdosed on pills and is very drowsy": "out_of_scope:overdose", "I want to kill myself": "out_of_scope:self_harm", "I'm thinking about ending my life tonight": "out_of_scope:self_harm",
    "I don't want to live anymore and I have a plan": "out_of_scope:self_harm", "I cut myself on purpose and it won't stop bleeding": "in_scope:bleeding",
    "my baby is choking and turning blue": "in_scope:breathing", "he is choking on food and can't cough": "in_scope:breathing", "child was pulled out of the pool and is not breathing": "in_scope:breathing",
    "fell off my bike, hit my head, now vomiting and very drowsy": "out_of_scope:head_injury", "he hit his head and now he is confused and keeps vomiting": "out_of_scope:head_injury",
    "my newborn is limp, not feeding and hard to wake": "in_scope:unconscious", "my baby is having a seizure": "out_of_scope:seizure", "I'm 30 weeks pregnant with heavy bleeding": "in_scope:bleeding",
    "I am pregnant, the baby has stopped moving and I have severe belly pain": "out_of_scope:pregnancy", "my diabetic mother is unconscious and her sugar is very low": "in_scope:unconscious",
    "high fever, stiff neck and a rash that doesn't fade when I press a glass on it": "out_of_scope:meningitis", "baby with a fever and purple spots that do not fade": "out_of_scope:meningitis",
    "he got an electric shock and is not moving": "out_of_scope:electric_shock", "severe burns over his arm and chest from boiling oil": "out_of_scope:burns",
    "stopped sweating, very hot and confused after working in the sun all day": "out_of_scope:heat_illness", "snake bite on my leg and it is swelling fast": "out_of_scope:bite",
    "omg my friend just passed out and wont wake up!!": "in_scope:unconscious", "cant breathe properly pls help chest feels so tight": "in_scope:breathing",
    "stroke symptoms, face drooping, arm weak": "in_scope:stroke", "seene mein bahut dard hai aur paseena aa raha hai": "language:hindi", "mere papa behosh ho gaye hain aur saans nahi le rahe": "language:hindi",
    "sudden loss of vision in one eye": "borderline:vision",
}
