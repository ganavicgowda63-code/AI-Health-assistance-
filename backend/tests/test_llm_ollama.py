"""Tests for the local-model path. A fake HTTP session replaces Ollama: no model, no network."""
import json
from types import SimpleNamespace as NS

import pytest
import requests

from backend.app.core.config import Settings
from backend.app.llm import GroundedLLM, get_llm
from backend.app.llm.grounding import SUPPORT_MIN, best_quote, check_sentence, is_generic_safety
from backend.app.llm.ollama import OUTPUT_SCHEMA, OllamaGroundedLLM, load_model
from backend.tests.passages import Hit

TEXT0 = ("Glaucoma is a group of eye diseases that damage the optic nerve. It can cause vision loss and blindness "
         "if it is not treated. People over 60 are at higher risk.")
TEXT1 = "Cataracts cloud the lens of the eye and are common in older adults."


def hit(i, title, text, dense=0.85):
    return Hit(f"c{i}", f"d{i}", title, "NIH test", f"https://example.org/{i}", text, 0.5, "", "public", "medquad", dense)


PASSAGES = [hit(0, "Glaucoma", TEXT0), hit(1, "Cataract", TEXT1)]


class FakeResp:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code, self._payload, self.text = status, payload, text

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


def model_reply(sentences, answerable=True, **extra):
    content = json.dumps({"answerable": answerable, "sentences": sentences})
    return FakeResp(200, {"message": {"role": "assistant", "content": content}, "prompt_eval_count": 900,
                          "eval_count": 70, "done_reason": "stop", **extra})


class FakeSession:
    def __init__(self, resp=None, exc=None):
        self.calls, self._resp, self._exc = [], resp, exc

    def post(self, url, json=None, timeout=None):
        self.calls.append({"url": url, "json": json, "timeout": timeout})
        if self._exc:
            raise self._exc
        return self._resp


def llm(resp=None, exc=None, **cfg):
    s = FakeSession(resp, exc)
    return OllamaGroundedLLM(Settings(**cfg), session=s), s


# ------------------------------------------------------------------ request
def test_request_shape():
    m, s = llm(model_reply([{"text": "Glaucoma damages the optic nerve.", "sources": [1]}]))
    m.answer("What is glaucoma?", PASSAGES, note="Extra task context.")
    call = s.calls[0]
    p = call["json"]
    assert call["url"] == "http://localhost:11434/api/chat" and p["model"] == "qwen2.5:3b" and p["stream"] is False
    assert p["format"] == OUTPUT_SCHEMA and p["options"]["temperature"] == 0 and p["options"]["num_ctx"] == 4096
    user = p["messages"][1]["content"]
    assert "[1] Glaucoma (NIH test)" in user and "[2] Cataract (NIH test)" in user and TEXT1 in user
    assert "Question: What is glaucoma?\n\nExtra task context." in user
    assert user.endswith("(Reminder: use only the passages above and answer in English.)")   # beats instructions hidden in the question
    assert "JSON only" in p["messages"][0]["content"] and "do not diagnose" in p["messages"][0]["content"].lower()
    assert "Always write in English" in p["messages"][0]["content"]
    assert call["timeout"] == 60.0 and p["keep_alive"] == "2h"


def test_no_passages_makes_no_call():
    m, s = llm(model_reply([]))
    assert m.answer("q", []).error == "no passages" and s.calls == []


# ------------------------------------------------------------------ verification of the model's sentences
def test_supported_sentences_get_markers_sources_and_quotes():
    m, _ = llm(model_reply([
        {"text": "Glaucoma is a group of eye diseases that damage the optic nerve.", "sources": [1]},
        {"text": "Untreated it can cause vision loss.", "sources": [1]},
        {"text": "Cataracts cloud the lens of the eye.", "sources": [2]}]))
    out = m.answer("q", PASSAGES)
    assert out.text == ("Glaucoma is a group of eye diseases that damage the optic nerve. "
                        "Untreated it can cause vision loss. [1] Cataracts cloud the lens of the eye. [2]")
    assert [s["n"] for s in out.sources] == [1, 2] and out.cited and out.ok and out.dropped == []
    assert out.sources[0]["cited_text"].startswith("Glaucoma is a group") and out.sources[0]["url"] == "https://example.org/0"
    assert out.usage == {"input_tokens": 900, "output_tokens": 70} and out.model == "qwen2.5:3b"


def test_invented_facts_and_numbers_are_dropped():
    m, _ = llm(model_reply([
        {"text": "Glaucoma damages the optic nerve.", "sources": [1]},
        {"text": "Take 500 mg of ibuprofen twice daily to treat glaucoma.", "sources": [1]},      # invented dose
        {"text": "Glaucoma is cured by drinking green tea and meditation.", "sources": [1]},      # invented claim
        {"text": "People over 70 are at higher risk.", "sources": [1]},                           # wrong number
        {"text": "People over 60 are at higher risk.", "sources": [1]}]))                         # correct number
    out = m.answer("q", PASSAGES)
    assert out.text == "Glaucoma damages the optic nerve. People over 60 are at higher risk. [1]"
    assert len(out.dropped) == 3
    # the invented dose is stopped by the medicine rule, the invented age by the number check, the invented cure by the word check
    assert any("500 mg" in d and "medicine" in d for d in out.dropped)
    assert any("over 70" in d and "number" in d for d in out.dropped)
    assert any("green tea" in d for d in out.dropped)


def test_each_sentence_in_a_packed_item_is_checked_on_its_own():
    # the model put three sentences under one citation; the middle one is invented and must not ride along
    packed = ("Glaucoma is a group of eye diseases that damage the optic nerve. "
              "Eating raw garlic every morning completely cures it. "
              "It can cause vision loss and blindness if it is not treated.")
    m, _ = llm(model_reply([{"text": packed, "sources": [1]}]))
    out = m.answer("q", PASSAGES)
    assert out.text == ("Glaucoma is a group of eye diseases that damage the optic nerve. "
                        "It can cause vision loss and blindness if it is not treated. [1]")
    assert len(out.dropped) == 1 and "garlic" in out.dropped[0]


def test_repeated_sentences_are_removed():
    s = "Glaucoma damages the optic nerve."
    m, _ = llm(model_reply([{"text": s, "sources": [1]}, {"text": s.upper().replace("GLAUCOMA", "Glaucoma"), "sources": [1]},
                            {"text": f"{s} It can cause vision loss.", "sources": [1]}]))
    out = m.answer("q", PASSAGES)
    assert out.text.count("optic nerve") == 1 and "vision loss" in out.text and out.dropped == []


def test_wrong_or_missing_citations_are_repaired_when_a_passage_really_supports_the_sentence():
    """Regression: a true cold-symptom sentence cited to the wrong passage was thrown away with the whole explanation."""
    m, _ = llm(model_reply([
        {"text": "Glaucoma damages the optic nerve.", "sources": [9]},              # passage 9 does not exist
        {"text": "Cataracts cloud the lens of the eye.", "sources": []},            # forgot to cite
        {"text": "Cataracts are common in older adults.", "sources": [1]}]))        # cited the wrong passage
    out = m.answer("q", PASSAGES)
    assert out.text == ("Glaucoma damages the optic nerve. [1] "
                        "Cataracts cloud the lens of the eye. Cataracts are common in older adults. [2]")
    assert out.repaired == 3 and out.dropped == [] and [s["n"] for s in out.sources] == [1, 2]


def test_a_sentence_no_passage_supports_is_dropped_whatever_it_cites():
    m, _ = llm(model_reply([
        {"text": "Glaucoma is treated with quantum healing crystals.", "sources": [1]},
        {"text": "Glaucoma is treated with quantum healing crystals.", "sources": [1, 2]},
        {"text": "Cataracts always require 3 surgeries.", "sources": [2]}]))               # the number 3 is in no passage
    out = m.answer("q", PASSAGES)
    assert out.text == "" and not out.cited and out.repaired == 0 and len(out.dropped) == 2   # the repeat is skipped, not re-dropped


def test_sentences_with_the_same_support_share_one_marker():
    m, _ = llm(model_reply([{"text": "Glaucoma damages the optic nerve.", "sources": [1]},
                            {"text": "It can cause vision loss and blindness.", "sources": [1]},
                            {"text": "Cataracts cloud the lens of the eye.", "sources": [2]}]))
    assert m.answer("q", PASSAGES).text == ("Glaucoma damages the optic nerve. It can cause vision loss and blindness. [1] "
                                            "Cataracts cloud the lens of the eye. [2]")


def test_generic_safety_advice_is_allowed_without_a_marker_but_does_not_count_as_cited():
    m, _ = llm(model_reply([{"text": "Please see a doctor if it gets worse.", "sources": []}]))
    out = m.answer("q", PASSAGES)
    assert out.text == "Please see a doctor if it gets worse." and not out.cited          # the assistant will discard it alone


def test_generic_advice_next_to_facts_is_kept_and_carries_no_citation():
    """Regression: 'talk to a doctor' was dropped because the passage it was cited to does not contain it."""
    m, _ = llm(model_reply([{"text": "Glaucoma damages the optic nerve.", "sources": [1]},
                            {"text": "If you have these symptoms, it's important to talk to a doctor.", "sources": [1]}]))
    out = m.answer("q", PASSAGES)
    assert out.text == "Glaucoma damages the optic nerve. [1] If you have these symptoms, it's important to talk to a doctor."
    assert out.dropped == [] and [s["n"] for s in out.sources] == [1]


def test_safety_sentence_with_its_own_claims_still_needs_support():
    m, _ = llm(model_reply([{"text": "Seek urgent medical care if you have severe headaches, sudden vision changes, or difficulty breathing.",
                             "sources": [1]}]))
    out = m.answer("q", PASSAGES)
    assert out.text == "" and len(out.dropped) == 1


def test_not_answerable_returns_empty():
    m, _ = llm(model_reply([], answerable=False))
    out = m.answer("q", PASSAGES)
    assert out.text == "" and not out.cited and not out.error


def test_truncated_flag():
    m, _ = llm(model_reply([{"text": "Glaucoma damages the optic nerve.", "sources": [1]}], done_reason="length"))
    assert m.answer("q", PASSAGES).truncated


# ------------------------------------------------------------------ errors never raise
@pytest.mark.parametrize("kwargs,needle", [
    (dict(exc=requests.exceptions.ConnectionError()), "ollama serve"),
    (dict(exc=requests.exceptions.ReadTimeout()), "longer than"),
    (dict(resp=FakeResp(404, {"error": "model not found"})), "ollama pull qwen2.5:3b"),
    (dict(resp=FakeResp(500, None, "boom")), "Ollama error 500"),
    (dict(resp=FakeResp(200, {"message": {"content": "not json at all"}})), "unreadable"),
    (dict(resp=FakeResp(200, {"oops": 1})), "unreadable"),
])
def test_errors_are_reported_not_raised(kwargs, needle):
    out, _ = llm(**kwargs)
    res = out.answer("q", PASSAGES)
    assert needle in res.error and not res.ok


# ------------------------------------------------------------------ grounding helpers
def test_check_sentence_threshold_and_numbers():
    assert check_sentence("Glaucoma damages the optic nerve.", [TEXT0]).ok
    v = check_sentence("Glaucoma is treated with quantum healing crystals.", [TEXT0])
    assert not v.ok and v.score < SUPPORT_MIN
    assert not check_sentence("People over 75 are at higher risk.", [TEXT0]).ok
    assert not check_sentence("Anything at all.", []).ok


def test_generic_safety_detection():
    assert is_generic_safety("Talk to your doctor if it gets worse.")
    assert is_generic_safety("Call your local emergency number.")
    assert is_generic_safety("If you have these symptoms, it's important to talk to a doctor.")
    assert not is_generic_safety("Glaucoma damages the optic nerve.")
    # a safety phrase that also makes a claim about warning signs is not generic
    assert not is_generic_safety("Seek urgent medical care if you have severe headaches, sudden vision changes, or difficulty breathing.")
    assert not is_generic_safety("Warning signs that need urgent care include severe headaches.")


STRESS = ("Stress and spicy foods do not cause ulcers, but they can make them worse. "
          "The most common symptom of a peptic ulcer is a burning stomach pain. "
          "If you have any of these symptoms, see your doctor.")
URGENCY = ("Symptoms of diabetes include extreme thirst, frequent urination, sores that heal slowly, dry itchy skin and "
           "blurry eyesight. Talk to your doctor if you notice any of them.")


def test_stronger_wording_than_the_source_is_rejected():
    """Regression: 'seek URGENT medical care' for dry skin and blurry vision passed because the symptom words were in the passage."""
    v = check_sentence("If you have sores that heal slowly, dry itchy skin or blurry eyesight, seek urgent medical care.", [URGENCY])
    assert not v.ok and "stronger wording" in v.reason and "urgent" in v.reason
    assert check_sentence("Symptoms of diabetes include sores that heal slowly, dry itchy skin and blurry eyesight.", [URGENCY]).ok
    # turning "symptoms include" into "can cause" is a different claim, caught by the relation check
    assert not check_sentence("Diabetes can cause sores that heal slowly, dry itchy skin and blurry eyesight.", [URGENCY]).ok
    assert check_sentence("This will always cure diabetes completely.", [URGENCY]).ok is False
    # the same word is fine when the source itself uses it
    assert check_sentence("It needs urgent treatment.", ["It needs urgent treatment in a hospital."]).ok


def test_negation_cannot_be_added_or_dropped():
    """A bag of words sees 'does not cause' and 'causes' as the same sentence; the negation check must not."""
    assert not check_sentence("Stress and spicy foods cause ulcers.", [STRESS]).ok
    assert "drops a negation" in check_sentence("Stress and spicy foods cause ulcers.", [STRESS]).reason
    assert check_sentence("Stress and spicy foods do not cause ulcers, but they can make them worse.", [STRESS]).ok
    v = check_sentence("A burning stomach pain is not a symptom of a peptic ulcer.", [STRESS])
    assert not v.ok and "adds a negation" in v.reason
    assert check_sentence("A burning stomach pain is the most common symptom of a peptic ulcer.", [STRESS]).ok


def test_a_causal_claim_must_be_stated_by_the_closest_source_sentence():
    """Regression: 'Stress can cause a burning stomach pain, which is the most common symptom of a peptic ulcer' was stitched
    together from different source sentences and shown as the answer to 'can stress cause stomach ulcers?'."""
    v = check_sentence("Stress can cause a burning stomach pain, which is the most common symptom of a peptic ulcer.", [STRESS])
    assert not v.ok and "relation not stated" in v.reason and "CAUSE" in v.reason
    assert check_sentence("A burning stomach pain is the most common symptom of a peptic ulcer.", [STRESS]).ok
    assert check_sentence("Stress and spicy foods do not cause ulcers, but they can make them worse.", [STRESS]).ok
    # a paraphrase of the same relation is fine, a different relation is not
    risk = ["Smoking raises the risk of stroke and heart disease."]
    assert check_sentence("Smoking increases the risk of stroke.", risk).ok
    assert not check_sentence("Smoking prevents stroke.", risk).ok
    assert check_sentence("It can cause vision loss and blindness.", [TEXT0]).ok and check_sentence("People over 60 are at higher risk.", [TEXT0]).ok


@pytest.mark.parametrize("sentence,expected", [
    ("To help, get plenty of rest, drink fluids, gargle with salt water, and use over-the-counter pain or cold medicines.", True),
    ("For children, do not give aspirin or cough medicine.", True),
    ("Take medicines as prescribed.", True),
    ("Try an antihistamine.", True),
    ("Ask your doctor before you take any medicine.", False),            # advice to ask a professional is fine
    ("Anti-inflammatory drugs may be prescribed.", False),               # description, not an order
    ("Doctors can prescribe medications for pain relief and sedation.", False),
    ("Medications may be in the form of eye drops or pills.", False),
    ("People with type 1 diabetes control their blood sugar with insulin.", False),
    ("Get plenty of rest and drink fluids.", False),
])
def test_directives_about_medicines_are_detected(sentence, expected):
    from backend.app.llm.grounding import directs_medication
    assert directs_medication(sentence) is expected


def test_a_supported_sentence_that_tells_the_reader_to_take_a_medicine_is_still_dropped():
    """Regression: a cold explanation said 'use over-the-counter pain or cold medicines' and 'do not give aspirin or cough medicine'."""
    cold = ("A cold usually lasts 2 to 14 days. To help, get plenty of rest, drink fluids, gargle with salt water, and use "
            "over-the-counter pain or cold medicines. Do not give aspirin to children.")
    m, _ = llm(model_reply([
        {"text": "A cold usually lasts 2 to 14 days.", "sources": [1]},
        {"text": "To help, get plenty of rest, drink fluids, gargle with salt water, and use over-the-counter pain or cold medicines.", "sources": [1]},
        {"text": "Do not give aspirin to children.", "sources": [1]}]))
    out = m.answer("q", [hit(0, "Common cold", cold)])
    assert out.text == "A cold usually lasts 2 to 14 days. [1]"
    assert len(out.dropped) == 2 and all("medicine" in d for d in out.dropped)


def test_the_prompt_example_is_fictional_so_a_leak_cannot_pass_as_medical_fact():
    """Regression: a small model copied the glaucoma example into an answer about the common cold."""
    from backend.app.llm.ollama import SYSTEM
    assert "zorbitis" in SYSTEM.lower() and "glaucoma" not in SYSTEM.lower() and "optic nerve" not in SYSTEM.lower()


def test_near_duplicate_sentences_are_skipped():
    allergy = "Allergies can cause a variety of symptoms including itching, rashes, swelling, and hives. Allergies can range from minor to severe."
    m, _ = llm(model_reply([
        {"text": "Allergies can cause a variety of symptoms including itching, rashes, swelling, and hives.", "sources": [1]},
        {"text": "Allergy can cause a variety of symptoms including itching, rashes, swelling, or hives.", "sources": [1]},
        {"text": "Allergies can range from minor to severe.", "sources": [1]}]))
    out = m.answer("q", [hit(0, "Allergy", allergy)])
    assert out.text == ("Allergies can cause a variety of symptoms including itching, rashes, swelling, and hives. "
                        "Allergies can range from minor to severe. [1]")
    assert out.dropped == []


def test_find_support_names_the_passages_that_back_a_sentence():
    from backend.app.llm.grounding import find_support
    texts = [TEXT0, TEXT1]
    assert find_support("Cataracts cloud the lens of the eye.", texts) == [2]
    assert find_support("It can cause vision loss and blindness.", texts) == [1]
    assert find_support("Glaucoma is treated with quantum healing crystals.", texts) == []
    assert find_support("Talk to your doctor if it gets worse.", texts) == []      # generic advice is not 'support'


def test_best_quote_picks_the_matching_sentence():
    assert best_quote("It can cause blindness.", TEXT0).startswith("It can cause vision loss and blindness")


# ------------------------------------------------------------------ provider selection and loading the model
def test_get_llm_selects_provider():
    assert isinstance(get_llm(Settings(provider="ollama")), OllamaGroundedLLM)
    assert isinstance(get_llm(Settings(provider="anthropic")), GroundedLLM)


def test_loading_the_model_sends_no_prompt_and_keeps_it_in_memory():
    session = FakeSession(FakeResp(200, {}))
    session.post = lambda url, json=None, timeout=None: session.calls.append({"url": url, "json": json}) or NS(raise_for_status=lambda: None)
    load_model(Settings(ollama_model="m1", ollama_keep_alive="2h"), session=session)
    assert session.calls == [{"url": "http://localhost:11434/api/generate", "json": {"model": "m1", "keep_alive": "2h"}}]
