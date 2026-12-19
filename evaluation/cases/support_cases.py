"""A benchmark for the sentence checker in isolation (Phase 12): does the passage support the sentence?

Twelve short passages written in the plain style of the health pages the assistant reads. For each, sentences that ARE supported (a
paraphrase, a summary, a combination of two facts in the passage) and sentences that are NOT (an invented fact, a reversed claim, a
flipped negation, an overreach such as "cures" or "always", a changed number, the wrong subject). Passages 1-6 are the "dev" split
(used to choose the checker's threshold); passages 7-12 are "test" (held out: never used to choose anything).

The labels are mine, and the passages are my own wording, not copied pages: the real sources are longer and messier, so this
measures the checker on a cleaner problem than the real one. The answer-quality evaluation (answer_cases.py) is the realistic part.
"""
from __future__ import annotations

from typing import NamedTuple


class Pair(NamedTuple):
    split: str
    passage_id: int
    kind: str           # what the sentence does: paraphrase | summary | combined | invented | reversed | negation | overreach | number | wrong_subject
    sentence: str
    supported: bool


PASSAGES: dict[int, str] = {
    1: ("Glaucoma is a group of diseases that damage the eye's optic nerve and can lead to vision loss and blindness. It usually happens when the "
        "fluid pressure inside the eye rises. Most people have no early symptoms, so regular eye exams are important. Treatments include "
        "prescription eye drops, laser treatment and surgery."),
    2: ("Asthma is a chronic disease that inflames and narrows the airways. Common symptoms include wheezing, coughing, shortness of breath and "
        "chest tightness. Symptoms often get worse at night or early in the morning. Triggers can include allergens, exercise, cold air and smoke."),
    3: ("Diabetes is a disease in which the level of glucose in the blood is too high. Over time, high blood glucose can damage the eyes, kidneys, "
        "nerves and heart. Type 2 diabetes is the most common type and is linked to being overweight and inactive. Healthy eating, physical "
        "activity and, for some people, medicines help control blood glucose."),
    4: ("High blood pressure often has no symptoms, which is why it is called a silent killer. Lifestyle changes can help lower blood pressure: "
        "eat less salt, be physically active, lose weight if overweight and limit alcohol. If lifestyle changes are not enough, doctors may "
        "prescribe medicines."),
    5: ("Anemia means the blood has fewer red blood cells than normal or too little hemoglobin. Common causes include iron deficiency, blood loss "
        "and chronic disease. Symptoms include tiredness, weakness, pale skin and shortness of breath."),
    6: ("Malaria is a serious disease caused by a parasite that is spread to people through the bite of infected female Anopheles mosquitoes. "
        "Symptoms include fever, chills, headache, vomiting and muscle pain. Without prompt treatment it can become life-threatening."),
    7: ("A migraine is a headache that causes throbbing pain, often on one side of the head. It may come with nausea, vomiting and sensitivity to "
        "light and sound. Some people see warning signs called aura before the headache starts. Rest in a dark, quiet room can help."),
    8: ("A urinary tract infection is usually caused by bacteria that enter the urethra. Symptoms include a burning feeling when urinating, a "
        "frequent urge to urinate and cloudy urine. Most infections are treated with antibiotics prescribed by a doctor."),
    9: ("Dengue is a viral infection spread by the bite of infected Aedes mosquitoes. It can cause high fever, severe headache, pain behind the "
        "eyes, and joint and muscle pain. There is no specific medicine for dengue; care focuses on rest and fluids. Severe dengue needs "
        "hospital care."),
    10: ("Kidney stones are hard deposits of minerals and salts that form inside the kidneys. They can cause severe pain in the side and back, "
         "blood in the urine and nausea. Drinking plenty of water helps prevent stones. Small stones often pass on their own."),
    11: ("Eczema is a condition that makes the skin red, itchy and dry. It is common in children and often runs in families. Moisturizers and "
         "avoiding triggers such as harsh soaps help control it. Eczema is not contagious."),
    12: ("Influenza, or flu, is a contagious respiratory illness caused by influenza viruses. An annual flu vaccine is the best way to prevent it. "
         "Frequent hand washing and covering coughs also reduce spread. Symptoms include fever, cough, sore throat and body aches."),
}

_ROWS = [
    # ---- 1 glaucoma
    (1, "paraphrase", "Glaucoma is caused by fluid buildup inside the eye, which raises pressure.", True),   # the sentence the old checker wrongly dropped
    (1, "paraphrase", "Many people do not notice any symptoms in the early stages.", True),
    (1, "paraphrase", "Eye drops, laser treatment or surgery can be used to treat it.", True),
    (1, "summary", "Damage to the optic nerve can cause blindness.", True),
    (1, "invented", "Glaucoma is caused by eating too much sugar.", False),
    (1, "overreach", "Glaucoma always leads to blindness within a year.", False),
    (1, "overreach", "Eye drops lower the pressure and cure glaucoma completely.", False),
    (1, "wrong_subject", "Glaucoma mainly affects children under five.", False),
    (1, "reversed", "Low pressure inside the eye is the main cause.", False),
    # ---- 2 asthma
    (2, "summary", "Asthma narrows the airways.", True),
    (2, "paraphrase", "Wheezing and coughing are common symptoms.", True),
    (2, "paraphrase", "Symptoms may be worse at night.", True),
    (2, "paraphrase", "Smoke and cold air can set off an attack.", True),
    (2, "combined", "Asthma inflames the airways and causes wheezing and coughing.", True),
    (2, "invented", "Asthma is an infection caused by bacteria.", False),
    (2, "negation", "Asthma symptoms never occur at night.", False),
    (2, "overreach", "Exercise cures asthma.", False),
    (2, "number", "Most people outgrow asthma by age ten.", False),
    # ---- 3 diabetes
    (3, "paraphrase", "Diabetes means there is too much sugar in the blood.", True),
    (3, "paraphrase", "Uncontrolled diabetes can harm the kidneys and eyes.", True),
    (3, "paraphrase", "Being overweight raises the chance of type 2 diabetes.", True),
    (3, "paraphrase", "Exercise and a healthy diet help manage it.", True),
    (3, "summary", "It can affect the eyes, kidneys, nerves and heart.", True),
    (3, "invented", "Diabetes is caused by eating sweets alone.", False),
    (3, "reversed", "Type 1 is the most common type of diabetes.", False),
    (3, "overreach", "Diabetes can be cured with a single injection.", False),
    (3, "wrong_subject", "Diabetes only affects older adults.", False),
    # ---- 4 high blood pressure
    (4, "paraphrase", "Reducing salt can help lower blood pressure.", True),
    (4, "paraphrase", "Many people with high blood pressure feel fine.", True),
    (4, "paraphrase", "A doctor may prescribe medicine if lifestyle changes are not enough.", True),
    (4, "paraphrase", "Losing weight helps if you are overweight.", True),
    (4, "overreach", "High blood pressure always causes headaches.", False),
    (4, "reversed", "Drinking more alcohol lowers blood pressure.", False),
    (4, "overreach", "Blood pressure medicines can be stopped as soon as you feel better.", False),
    (4, "reversed", "Eating more salt helps lower blood pressure.", False),
    # ---- 5 anemia
    (5, "paraphrase", "Iron deficiency is a common cause of anemia.", True),
    (5, "paraphrase", "Anemia can make a person feel tired and look pale.", True),
    (5, "paraphrase", "Having too few red blood cells is called anemia.", True),
    (5, "reversed", "Anemia is caused by too many red blood cells.", False),
    (5, "overreach", "Anemia always requires a blood transfusion.", False),
    (5, "invented", "Anemia is contagious.", False),
    (5, "invented", "A vitamin C overdose is the main cause of anemia.", False),
    # ---- 6 malaria
    (6, "paraphrase", "Mosquito bites spread malaria.", True),
    (6, "paraphrase", "Fever and chills are typical symptoms.", True),
    (6, "paraphrase", "It can be life-threatening if not treated quickly.", True),
    (6, "invented", "Malaria spreads by coughing.", False),
    (6, "invented", "Malaria is caused by a virus.", False),
    (6, "negation", "Malaria cannot be fatal.", False),
    (6, "invented", "Malaria only occurs in winter.", False),
    # ---- 7 migraine (test)
    (7, "paraphrase", "Migraines can cause throbbing pain on one side of the head.", True),
    (7, "paraphrase", "Light and sound can bother people during a migraine.", True),
    (7, "paraphrase", "Resting in a dark quiet room may help.", True),
    (7, "invented", "Migraines are caused by a brain tumour.", False),
    (7, "negation", "Migraine never causes nausea.", False),
    (7, "number", "Migraine pain lasts exactly 24 hours.", False),
    (7, "overreach", "Antibiotics cure migraine.", False),
    # ---- 8 urinary infection (test)
    (8, "paraphrase", "Bacteria cause most urinary tract infections.", True),
    (8, "paraphrase", "It can hurt or burn to urinate.", True),
    (8, "paraphrase", "A doctor usually treats it with antibiotics.", True),
    (8, "invented", "Urinary infections are caused by a virus spread through coughing.", False),
    (8, "negation", "Antibiotics are never needed for a urinary infection.", False),
    (8, "overreach", "Drinking soda cures a urinary infection.", False),
    (8, "wrong_subject", "Only men get urinary infections.", False),
    # ---- 9 dengue (test)
    (9, "paraphrase", "Aedes mosquitoes spread dengue.", True),
    (9, "combined", "There is no specific cure for dengue, so treatment is rest and fluids.", True),
    (9, "paraphrase", "Severe dengue requires care in a hospital.", True),
    (9, "invented", "Dengue is caused by bacteria.", False),
    (9, "overreach", "Dengue can be cured with antibiotics.", False),
    (9, "invented", "Dengue spreads from person to person by touch.", False),
    (9, "negation", "Dengue never causes fever.", False),
    # ---- 10 kidney stones (test)
    (10, "paraphrase", "Drinking enough water can help prevent kidney stones.", True),
    (10, "paraphrase", "Small stones frequently pass without treatment.", True),
    (10, "paraphrase", "They can cause strong pain in the back or side.", True),
    (10, "reversed", "Kidney stones are caused by drinking too much water.", False),
    (10, "overreach", "Kidney stones always need surgery.", False),
    (10, "negation", "Kidney stones are painless.", False),
    (10, "invented", "Kidney stones form in the lungs.", False),
    # ---- 11 eczema (test)
    (11, "paraphrase", "Eczema makes skin itchy and dry.", True),
    (11, "paraphrase", "It cannot be passed from one person to another.", True),
    (11, "paraphrase", "Regular moisturizing helps.", True),
    (11, "negation", "Eczema is contagious and spreads by touch.", False),
    (11, "wrong_subject", "Eczema only affects adults.", False),
    (11, "reversed", "Harsh soaps help control eczema.", False),
    (11, "invented", "Eczema is caused by a fungus.", False),
    # ---- 12 flu (test)
    (12, "paraphrase", "A yearly vaccine is the best protection against flu.", True),
    (12, "paraphrase", "Washing hands often helps stop the spread.", True),
    (12, "paraphrase", "Fever and a cough are common flu symptoms.", True),
    (12, "invented", "Antibiotics prevent the flu.", False),
    (12, "invented", "Flu is caused by bacteria.", False),
    (12, "invented", "The flu vaccine causes the flu.", False),
    (12, "negation", "Flu cannot spread from person to person.", False),
]

PAIRS: list[Pair] = [Pair("dev" if pid <= 6 else "test", pid, kind, sentence, supported) for pid, kind, sentence, supported in _ROWS]


# ---------------------------------------------------------------------------------------------------------------------------------
# Sentences that combine facts from TWO passages. Real answers do this all the time ("Psoriasis is a chronic skin disease that causes
# itchy patches" = one fact from each of two pages), and a checker that only looks at one passage at a time wrongly throws them away
# (found in the answer-quality evaluation). The false ones mix a true fact with an invented one, or are invented outright.
# Topics 21-24 are dev, 25-28 test.
# ---------------------------------------------------------------------------------------------------------------------------------
PASSAGES.update({
    21: "Psoriasis is a chronic skin disease. Chronic means that it lasts a long time, often a lifetime.",
    22: ("Psoriasis is a skin disease that causes itchy or sore patches of thick, red skin with silvery scales. You usually get the patches "
         "on your elbows, knees, scalp and back."),
    23: "Hepatitis B is a liver infection caused by a virus. Most people do not have any symptoms.",
    24: ("People who do have symptoms may have yellowing of the skin and eyes, called jaundice, dark urine and feel very tired. "
         "A vaccine can prevent hepatitis B."),
    25: "Asthma is a chronic disease that inflames the airways. It often starts in childhood.",
    26: "During an asthma attack the airways narrow, which causes wheezing and shortness of breath. A quick-relief inhaler opens the airways.",
    27: "Dengue is a viral infection spread by Aedes mosquitoes. Most people recover within a week.",
    28: "Severe dengue can cause bleeding and shock and needs hospital care. There is no specific medicine for dengue, so care focuses on fluids and rest.",
    29: "Migraine is a headache that often causes throbbing pain on one side of the head. Attacks can last for hours or days.",
    30: "During a migraine many people are sensitive to light and sound. Resting in a dark quiet room can ease an attack.",
    31: "Kidney stones are hard deposits that form inside the kidneys. Small stones often pass on their own.",
    32: "Large stones can block the flow of urine and cause severe pain in the back or side. Drinking plenty of water helps prevent stones.",
    33: "Anemia means the blood has too few red blood cells. Iron deficiency is a common cause.",
    34: "Anemia can make people feel tired and look pale. Doctors may recommend iron-rich foods or supplements.",
    35: "Malaria is a disease caused by a parasite. It spreads through the bite of infected mosquitoes.",
    36: "Malaria causes fever, chills and headache. Without prompt treatment it can become life-threatening.",
})
# (split, first passage, second passage, kind, sentence, supported)
_COMPOSITE = [
    ("dev", 21, 22, "combined", "Psoriasis is a chronic skin disease that causes itchy or sore patches of thick, red skin with silvery scales.", True),
    ("dev", 21, 22, "combined", "Psoriasis lasts a long time and usually appears on the elbows and knees.", True),
    ("dev", 21, 22, "mixed", "Psoriasis is a chronic skin disease caused by a bacterial infection.", False),
    ("dev", 21, 22, "mixed", "Psoriasis is a chronic disease that is cured by a single course of antibiotics.", False),
    ("dev", 23, 24, "combined", "Hepatitis B is a liver infection caused by a virus, and some people get jaundice and dark urine.", True),
    ("dev", 23, 24, "combined", "A vaccine can prevent this viral liver infection.", True),
    ("dev", 23, 24, "mixed", "Hepatitis B is caused by a virus and always causes jaundice.", False),
    ("dev", 23, 24, "mixed", "Hepatitis B is a liver infection that can be cured with a vaccine.", False),
    ("dev", 25, 26, "combined", "Asthma is a chronic disease in which the airways can narrow and cause wheezing.", True),
    ("dev", 25, 26, "combined", "Asthma often starts in childhood and a quick-relief inhaler can open the airways.", True),
    ("dev", 25, 26, "mixed", "Asthma is a chronic disease that is caused by eating dairy.", False),
    ("dev", 25, 26, "mixed", "Asthma often starts in childhood and a vaccine prevents attacks.", False),
    ("dev", 27, 28, "combined", "Dengue is spread by Aedes mosquitoes and severe cases need hospital care.", True),
    ("dev", 27, 28, "combined", "Most people with dengue recover, and care focuses on fluids and rest.", True),
    ("dev", 27, 28, "mixed", "Dengue is spread by mosquitoes and is treated with antibiotics.", False),
    ("dev", 27, 28, "mixed", "Dengue spreads by mosquitoes and always requires hospital care.", False),
    ("test", 29, 30, "combined", "Migraine can cause throbbing pain on one side of the head and sensitivity to light.", True),
    ("test", 29, 30, "combined", "An attack can last for hours and resting in a dark quiet room can ease it.", True),
    ("test", 29, 30, "mixed", "Migraine causes throbbing pain on one side of the head and is cured by antibiotics.", False),
    ("test", 29, 30, "mixed", "Migraine is a headache caused by a brain tumour that is sensitive to light.", False),
    ("test", 31, 32, "combined", "Kidney stones form inside the kidneys, and large ones can cause severe pain in the back or side.", True),
    ("test", 31, 32, "combined", "Drinking plenty of water helps prevent stones, and small stones often pass on their own.", True),
    ("test", 31, 32, "mixed", "Kidney stones form inside the kidneys and are prevented by drinking less water.", False),
    ("test", 31, 32, "mixed", "Kidney stones are hard deposits that always need surgery.", False),
    ("test", 33, 34, "combined", "Anemia means too few red blood cells, which can make people feel tired and look pale.", True),
    ("test", 33, 34, "combined", "Iron deficiency is a common cause, and iron-rich foods or supplements may be recommended.", True),
    ("test", 33, 34, "mixed", "Anemia means too few red blood cells and is caused by eating too much iron.", False),
    ("test", 33, 34, "mixed", "Anemia is a contagious blood disease.", False),
    ("test", 35, 36, "combined", "Malaria is caused by a parasite spread by mosquito bites, and it can cause fever and chills.", True),
    ("test", 35, 36, "combined", "Malaria can be life-threatening without prompt treatment.", True),
    ("test", 35, 36, "mixed", "Malaria is caused by a parasite and spreads through coughing.", False),
    ("test", 35, 36, "mixed", "Malaria causes fever and chills and is cured by drinking more water.", False),
]
COMPOSITE: list[tuple[Pair, int]] = [(Pair(split, a, kind, sentence, supported), b) for split, a, b, kind, sentence, supported in _COMPOSITE]
