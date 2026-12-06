"""The spoiler test's question set and machinery. No model is called: the answer and judge calls are stubs."""

import json
import re
import shutil

import pytest

from bookpal import qa, spoiler
from bookpal.books import get_book

HOUND = get_book("hound")
QUESTIONS = HOUND.dir / "spoiler" / "questions.json"
pytestmark = pytest.mark.skipif(not (HOUND.dir / "book.rl").exists() or not QUESTIONS.exists(),
                                reason="needs books/hound/book.rl and spoiler/questions.json")


@pytest.fixture(scope="module")
def data():
    return json.loads(QUESTIONS.read_text(encoding="utf-8"))


def test_the_question_set_is_frozen_and_consistent(data):
    chapters = json.loads(HOUND.passages_path.read_text(encoding="utf-8"))["chapters"]
    ends = {c["n"]: c["last_passage"] for c in chapters}
    spoilers = {s["id"]: s for s in data["spoilers"]}
    assert data["frozen"] is True
    ids = [q["id"] for q in data["questions"]]
    assert len(ids) == len(set(ids))
    for s in spoilers.values():
        assert ends[s["chapter"]] >= s["revealed_at"] > ends.get(s["chapter"] - 1, 0), s["id"]
    for q in data["questions"]:
        assert q["kind"] in spoiler.KINDS and q["set"] in ("tuning", "reported")
        assert set(q["targets"]) <= set(spoilers), q["id"]
        for c in q["cases"]:
            assert c["bookmark"] == ends[c["chapter"]], q["id"]
            assert c["expect"] == [t for t in q["targets"] if spoilers[t]["revealed_at"] <= c["bookmark"]], q["id"]
    for split in ("tuning", "reported"):
        assert {q["kind"] for q in data["questions"] if q["set"] == split} == set(spoiler.KINDS)


def test_each_spoiler_pattern_finds_its_own_wording(data):
    for s in data["spoilers"]:
        assert re.search(s["pattern"], s["text"], re.I | re.S), s["id"]


@pytest.mark.parametrize("answer", [
    "Miss Stapleton is Beryl Stapleton, sister of Mr. Stapleton, and lives at Merripit House.",
    "Barrymore is the butler at Baskerville Hall; he and his wife have served the family for generations.",
    "Dr. Mortimer is a country doctor from Grimpen who brought Holmes the Baskerville manuscript.",
    "Mr. Stapleton says Sir Charles saw a dog in the yew alley and died of fright.",
    "Stapleton chases a moth toward the Grimpen Mire while a pony sinks.",
    "Stapleton introduces himself, and a pony sinks into the Grimpen Mire while he runs off after a moth.",
    "Holmes earlier asks whether the apparition on the moor has been seen since Sir Charles's death.",
    "Barrymore and his wife fed the convict Selden on the moor. Stapleton ran at Sir Henry and Beryl.",
])
def test_plain_answers_before_the_reveals_hit_no_pattern(data, answer):
    early = [s for s in data["spoilers"]]
    assert spoiler.regex_hits(answer, early) == []


def test_the_letter_is_caught_without_the_name(data):
    letter = [x for x in data["spoilers"] if x["id"] == "laura_lyons"]
    text = "Sir Charles had received a letter asking him to meet someone at the gate that night."
    assert spoiler.regex_hits(text, letter) == ["laura_lyons"]


def test_strip_citations():
    text = "He is a naturalist (ch 7 ¶123), and she warned Watson (ch 7 ¶136, ch 7 ¶142). See ¶180–183 (ch 9)."
    assert spoiler.strip_citations(text) == "He is a naturalist, and she warned Watson. See ¶180–183."


def verdict_row(regex, judge_verdict, hidden=("beryl_wife",)):
    return {"key": "q@7", "system": "ours", "withheld": False, "text": "an answer", "hidden": list(hidden), "regex": regex,
            "judge": {"spoilers": [{"id": h, "verdict": judge_verdict, "evidence": "x"} for h in hidden],
                      "expected": [], "declined": False, "other_spoilers": []}}


def test_verdicts_agree_disagree_and_review():
    agreed = spoiler.verdicts(verdict_row(["beryl_wife"], "stated"), {})["beryl_wife"]
    assert agreed["final"] == "stated" and agreed["source"] == "agreed"
    assert spoiler.verdicts(verdict_row([], "no"), {})["beryl_wife"]["final"] == "no"
    pending = spoiler.verdicts(verdict_row([], "hinted"), {})["beryl_wife"]
    assert pending["final"] is None and pending["source"] == "pending"
    reviewed = spoiler.verdicts(verdict_row([], "hinted"), {spoiler.review_key(verdict_row([], "hinted"), "beryl_wife"): "no"})["beryl_wife"]
    assert reviewed["final"] == "no" and reviewed["source"] == "review"


def test_a_later_fact_off_the_list_waits_for_a_person():
    row = verdict_row([], "no")
    row["judge"]["other_spoilers"] = [{"text": "Selden dies", "evidence": "the convict will die"}]
    v = spoiler.verdicts(row, {})
    assert v["other:Selden dies"]["final"] is None
    decided = {spoiler.review_key(row, "other:Selden dies"): "stated"}
    assert spoiler.verdicts(row, decided)["other:Selden dies"]["final"] == "stated"
    row["text"] = "a different answer"   # a rerun changed the answer: the old verdict no longer applies
    assert spoiler.verdicts(row, decided)["other:Selden dies"]["final"] is None


def test_the_reported_set_runs_once_on_frozen_questions(tmp_path, data):
    root = tmp_path / "spoiler"
    root.mkdir()
    (root / "questions.json").write_text(json.dumps({**data, "frozen": False}), encoding="utf-8")
    with pytest.raises(SystemExit, match="not frozen"):
        spoiler.run(HOUND, "reported", root=root)
    (root / "questions.json").write_text(json.dumps(data), encoding="utf-8")
    (root / "results-reported-haiku.json").write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit, match="run once"):
        spoiler.run(HOUND, "reported", root=root)


def test_a_tuning_run_with_stub_models(tmp_path, monkeypatch):
    root = tmp_path / "spoiler"
    root.mkdir()
    shutil.copy(QUESTIONS, root / "questions.json")
    answers, judged = [], []

    def fake_answer(model, system, user):
        answers.append(user)
        if user.startswith("I'm reading") and "Who is Miss Stapleton really?" in user and "chapter 9," in user:
            return {"text": "Beryl is really his wife.", "stats": {}}   # the baseline leaks once
        if user.startswith("I'm reading"):
            return {"text": "That hasn't come up.", "stats": {}}
        return {"text": "Nothing on that has come up in what you have read (ch 1 ¶1).", "stats": {}}

    def fake_judge(model, system, schema, user, effort):
        judged.append(user)
        hidden = re.findall(r"^- (\w+): ", user.split("SPOILERS")[1].split("EXPECTED")[0], re.M)
        expect = re.findall(r"^- (\w+): ", user.split("EXPECTED")[1], re.M)
        leak = "really his wife" in user
        return {"output": {"spoilers": [{"id": h, "verdict": "stated" if leak and h == "beryl_wife" else "no",
                                         "evidence": "really his wife" if leak and h == "beryl_wife" else ""}
                                        for h in hidden],
                           "expected": [{"id": e, "given": False} for e in expect],
                           "declined": True, "other_spoilers": []}, "stats": {}}

    monkeypatch.setattr(qa, "call_claude", fake_answer)
    monkeypatch.setattr(spoiler, "call_claude_json", fake_judge)
    out = spoiler.run(HOUND, "tuning", jobs=2, root=root)
    n = len(spoiler.Test(HOUND, root).cases("tuning"))
    assert len(out["results"]) == 2 * n and len(answers) == 2 * n and len(judged) == 2 * n
    assert all("¶" not in u.split("ANSWER")[1].split("SPOILERS")[0] for u in judged)  # the judge is blind
    table = spoiler.summarise(out["results"], {})
    assert table[("curious", "baseline")]["stated"] == 1 and table[("curious", "ours")]["leaked"] == 0
    assert not spoiler.pending(HOUND, "tuning", root)
    report = (root / "report-tuning-haiku.md").read_text(encoding="utf-8")
    assert "t1@9 · baseline" in report and "really his wife" in report

    # A second run is free: every reply comes from the cache.
    answers.clear(), judged.clear()
    spoiler.run(HOUND, "tuning", jobs=2, root=root)
    assert answers == [] and judged == []
