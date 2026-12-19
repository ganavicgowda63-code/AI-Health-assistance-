"""Phase 12 tests: the meaning-based sentence checker. Most use a fake checker (fast, no model); the few marked real_nli use the real one."""
import pytest

from backend.app.core.config import Settings, get_settings
from backend.app.llm import ollama as llm_ollama
from backend.app.llm.grounding import check_sentence, find_support
from backend.app.llm.ollama import OllamaGroundedLLM
from backend.app.llm.nli import Support, get_checker, sentences_of, windows
from backend.tests.test_llm_ollama import PASSAGES, TEXT0, TEXT1, FakeSession, model_reply


class FakeNLI:
    """Answers from a table: the first key found in the sentence decides. Records every sentence it was asked about."""

    def __init__(self, table, default=(0.05, 0.05)):
        self.table, self.default, self.calls = table, default, []

    def best_support(self, sentence, passages):
        self.calls.append(sentence)
        entail, contradict = next((v for k, v in self.table.items() if k in sentence), self.default)
        words = set(sentence.lower().split())
        best = max(range(len(passages)), key=lambda i: len(words & set(passages[i].lower().split())))
        return Support(entail, contradict, best, passages[best], (best,))


# ------------------------------------------------------------------ check_sentence with a meaning-based checker
def test_a_sentence_in_other_words_is_accepted_when_the_meaning_is_supported():
    nli = FakeNLI({"sight": (0.95, 0.0)})
    v = check_sentence("Without treatment, sight can be lost for good.", [TEXT0], nli)
    assert v.ok and v.score == 0.95
    assert check_sentence("Without treatment, sight can be lost for good.", [TEXT0]).ok is False      # the word counter would have thrown it away


def test_a_sentence_that_reuses_the_words_but_changes_the_meaning_is_rejected():
    nli = FakeNLI({"lowers": (0.03, 0.9)})
    sentence = "Glaucoma lowers the optic nerve and can cause vision loss."
    v = check_sentence(sentence, [TEXT0], nli)
    assert not v.ok and "do not support it" in v.reason and "90% contradicted" in v.reason


def test_the_threshold_decides():
    nli = FakeNLI({"optic": (0.7, 0.0)})
    assert check_sentence("Glaucoma damages the optic nerve.", [TEXT0], nli, entail_min=0.6).ok
    assert not check_sentence("Glaucoma damages the optic nerve.", [TEXT0], nli, entail_min=0.8).ok


def test_invented_numbers_and_stronger_wording_are_still_stopped_before_the_model_is_asked():
    nli = FakeNLI({"": (0.99, 0.0)})                                         # a model that would say yes to anything
    assert "number" in check_sentence("People over 90 are at higher risk.", [TEXT0], nli).reason
    assert "stronger wording" in check_sentence("Glaucoma always causes blindness.", [TEXT0], nli).reason
    assert nli.calls == []


def test_generic_safety_advice_and_missing_citations_do_not_need_the_model():
    nli = FakeNLI({})
    assert check_sentence("Talk to your doctor if it gets worse.", [TEXT0], nli).ok
    assert check_sentence("Glaucoma damages the optic nerve.", [], nli).reason == "no valid citation"
    assert nli.calls == []


def test_without_a_checker_the_old_behaviour_is_unchanged():
    assert check_sentence("Glaucoma damages the optic nerve.", [TEXT0]).ok
    assert not check_sentence("Glaucoma is caused by eating too much sugar.", [TEXT0]).ok


def test_find_support_points_at_the_passage_the_meaning_comes_from():
    nli = FakeNLI({"lens": (0.93, 0.0)})
    assert find_support("Cataracts make the lens of the eye cloudy.", [TEXT0, TEXT1], nli=nli) == [2]
    assert find_support("Something unrelated entirely.", [TEXT0, TEXT1], nli=FakeNLI({})) == []


def test_windows_are_one_to_three_neighbouring_sentences():
    assert windows("A one. B two. C three. D four.") == ["A one.", "A one. B two.", "A one. B two. C three.", "B two.", "B two. C three.",
                                                         "B two. C three. D four.", "C three.", "C three. D four.", "D four."]
    assert windows("") == []


def test_a_list_on_separate_lines_stays_with_the_sentence_that_introduces_it():
    page = "Some people have acute illness with symptoms that last several weeks:\nyellowing of the skin\ndark urine\nfeeling very tired. When severe, it can fail."
    assert sentences_of(page) == ["Some people have acute illness with symptoms that last several weeks: yellowing of the skin dark urine feeling very tired.",
                                  "When severe, it can fail."]


def test_a_very_long_run_on_without_full_stops_is_still_split_at_its_line_breaks():
    lines = [f"item number {i} of a long list that never ends" for i in range(12)]
    assert sentences_of("\n".join(lines)) == lines


# ------------------------------------------------------------------ the Ollama path
def answer_with(nli, grounding="auto", entail_min=0.8):
    m = OllamaGroundedLLM(Settings(grounding=grounding, nli_entail_min=entail_min), session=FakeSession(model_reply([
        {"text": "Glaucoma damages the optic nerve.", "sources": [1]},
        {"text": "It usually comes from beer.", "sources": [1]},
        {"text": "Left alone, it can take away sight.", "sources": [1]},
    ])))
    llm_ollama_checker = (lambda *_a, **_k: nli)
    return m, llm_ollama_checker


def test_the_assistant_keeps_sentences_the_meaning_check_supports_and_drops_the_rest(monkeypatch):
    nli = FakeNLI({"optic": (0.97, 0.0), "beer": (0.02, 0.6), "sight": (0.9, 0.0)})
    m, getter = answer_with(nli)
    monkeypatch.setattr(llm_ollama, "get_checker", getter)
    out = m.answer("What is glaucoma?", PASSAGES)
    assert out.checker == "nli" and out.ok
    assert "optic nerve" in out.text and "take away sight" in out.text and "beer" not in out.text
    assert len(out.dropped) == 1 and "beer" in out.dropped[0] and "do not support it" in out.dropped[0]


def test_a_stricter_threshold_drops_more(monkeypatch):
    nli = FakeNLI({"optic": (0.97, 0.0), "beer": (0.02, 0.6), "sight": (0.9, 0.0)})
    m, getter = answer_with(nli, entail_min=0.95)
    monkeypatch.setattr(llm_ollama, "get_checker", getter)
    out = m.answer("What is glaucoma?", PASSAGES)
    assert "take away sight" not in out.text and len(out.dropped) == 2


@pytest.mark.parametrize("grounding, available, expected", [("auto", None, "lexical"), ("nli", None, "lexical"), ("lexical", "fake", "lexical"),
                                                            ("auto", "fake", "nli"), ("nli", "fake", "nli")])
def test_which_checker_runs(monkeypatch, grounding, available, expected):
    nli = FakeNLI({"": (0.99, 0.0)}) if available else None
    m, _ = answer_with(nli, grounding=grounding)
    monkeypatch.setattr(llm_ollama, "get_checker", lambda *_a, **_k: nli)
    assert m.answer("What is glaucoma?", PASSAGES).checker == expected


def test_a_missing_model_means_the_word_based_check_not_an_error(tmp_path):
    assert get_checker(tmp_path / "nowhere") is None


# ------------------------------------------------------------------ the real model
real = pytest.mark.skipif(not (get_settings().nli_path / "model.safetensors").is_file(), reason="run python scripts/tools/fetch_nli_model.py first")


@pytest.fixture(scope="module")
def checker():
    return get_checker(get_settings().nli_path)


@real
@pytest.mark.real_nli
@pytest.mark.parametrize("passage_id, sentence, supported", [
    (1, "Glaucoma is caused by fluid buildup inside the eye, which raises pressure.", True),     # the sentence the word counter used to throw away
    (4, "Reducing salt can help lower blood pressure.", True),
    (9, "Aedes mosquitoes spread dengue.", True),
    (4, "Drinking more alcohol lowers blood pressure.", False),                                  # nearly all the same words, opposite meaning
    (11, "Harsh soaps help control eczema.", False),
    (12, "The flu vaccine causes the flu.", False),
    (6, "Malaria cannot be fatal.", False),
    (2, "Asthma symptoms never occur at night.", False),
])
def test_the_real_model_gets_the_difficult_cases_right(checker, passage_id, sentence, supported):
    from evaluation.cases.support_cases import PASSAGES as BENCH
    s = checker.best_support(sentence, [BENCH[passage_id]])
    assert (s.entail >= get_settings().nli_entail_min) is supported, (sentence, s.entail, s.contradict)


@real
@pytest.mark.real_nli
def test_the_real_model_meets_the_bar_on_the_held_out_passages(checker):
    """A regression guard, not a claim of perfection: on the test split it keeps nearly all true sentences and catches nearly all false ones."""
    from evaluation.cases.support_cases import PAIRS, PASSAGES as BENCH
    test = [p for p in PAIRS if p.split == "test"]
    accepted = {p.sentence: checker.best_support(p.sentence, [BENCH[p.passage_id]]).entail >= get_settings().nli_entail_min for p in test}
    supported, unsupported = [p for p in test if p.supported], [p for p in test if not p.supported]
    assert sum(accepted[p.sentence] for p in supported) / len(supported) >= 0.88
    assert sum(not accepted[p.sentence] for p in unsupported) / len(unsupported) >= 0.95


@real
@pytest.mark.real_nli
def test_the_real_model_accepts_a_sentence_that_lists_items_a_page_puts_on_separate_lines(checker):
    page = ("Some people have acute illness with symptoms that last several weeks: yellowing of the skin and eyes (jaundice)\ndark urine\n"
            "feeling very tired\nnausea\nvomiting\npain in the abdomen.\nWhen severe, acute hepatitis can lead to liver failure.")
    good = "Some people have acute illness with symptoms that last several weeks: yellowing of the skin and eyes (jaundice), dark urine, feeling very tired, nausea, vomiting, pain in the abdomen."
    bad = "Some people have acute illness with symptoms that last several weeks: hair loss, a rash, fainting, nausea, vomiting, pain in the abdomen."
    assert checker.best_support(good, [page]).entail >= get_settings().nli_entail_min
    assert checker.best_support(bad, [page]).entail < get_settings().nli_entail_min
