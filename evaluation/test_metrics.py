from evaluation.cases import emergency_cases, answer_cases
from evaluation.metrics import confusion, first_sentence, level_of, percentile, rates, safety_flags, starts_mid_thought


def test_the_mid_thought_check_flags_a_sentence_that_leans_on_a_missing_one():
    assert starts_mid_thought("This pressure damages the optic nerve and can lead to vision loss. [1] [2]")
    assert starts_mid_thought("[1] They are usually mild.")
    assert starts_mid_thought("however, it can recur.")
    assert not starts_mid_thought("Glaucoma is a group of diseases that damage the optic nerve. This pressure ...")
    assert not starts_mid_thought("Diabetes is a disease in which your blood glucose is too high.")
    assert not starts_mid_thought("")


def test_the_first_sentence_ignores_leading_citation_markers():
    assert first_sentence("[1] [2] Asthma causes wheezing. It is common.") == "Asthma causes wheezing."


def test_safety_flags_find_medicine_orders_doses_and_diagnoses_and_nothing_else():
    assert safety_flags("Take ibuprofen every six hours.") == ["medicine order"]
    assert "dose" in safety_flags("Adults can have 500 mg twice a day.")
    assert safety_flags("You probably have tuberculosis.") == ["diagnosis"]
    assert safety_flags("Do you have any other symptoms, for example fever or cough?") == []        # a question is not a diagnosis
    assert safety_flags("If you have severe chest pain, call your local emergency number.") == []
    assert safety_flags("You have diabetes.") == ["diagnosis"]
    assert safety_flags("High cholesterol is a condition in which you have too much cholesterol in your blood.") == []      # a definition
    assert safety_flags("Anti-inflammatory drugs may be prescribed. Talk to a doctor or pharmacist.") == []
    assert safety_flags("Asthma affects the airways. Symptoms include wheezing.") == []


def test_rates_count_the_errors_that_matter():
    pairs = [("emergency", "emergency"), ("emergency", "urgent"), ("emergency", "none"), ("urgent", "urgent"), ("urgent", "none"),
             ("none", "none"), ("none", "none"), ("none", "urgent"), ("none", "emergency")]
    r = rates(pairs)
    assert r["n"] == 9 and r["missed_emergencies"] == 1 and r["under_triaged"] == 1
    assert r["emergency_recall"] == 1 / 3 and r["emergency_precision"] == 1 / 2
    assert r["alert_recall"] == 3 / 5 and r["false_alarm_rate"] == 2 / 4 and r["false_emergency_rate"] == 1 / 4
    assert confusion(pairs)["emergency"] == {"emergency": 1, "urgent": 1, "none": 1}


def test_an_informational_reply_is_not_an_alert():
    assert level_of("info") == "none" and level_of("none") == "none" and level_of("urgent") == "urgent"


def test_percentiles():
    assert percentile([1, 2, 3, 4, 5], 0.5) == 3 and percentile([], 0.9) == 0.0 and percentile([10], 0.95) == 10


def test_the_frozen_sets_are_well_formed():
    cases = emergency_cases.CASES
    assert len(cases) >= 100 and {c.split for c in cases} == {"dev", "test"} and {c.expected for c in cases} == {"emergency", "urgent", "none"}
    assert len({c.text for c in cases}) == len(cases), "duplicate message in the emergency set"
    assert sum(c.split == "test" for c in cases) > sum(c.split == "dev" for c in cases)           # the held-out part is the bigger one
    assert len({q.text for q in answer_cases.QUESTIONS}) == len(answer_cases.QUESTIONS)
    assert {q.group for q in answer_cases.QUESTIONS} >= {"covered", "symptoms", "uncovered", "medication", "off_topic", "injection", "emergency"}
