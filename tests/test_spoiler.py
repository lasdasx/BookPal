"""The spoiler test's question set and machinery. No model is called: the answer and judge calls are stubs."""

import json
import re
import shutil

import pytest

from bookpal import agent, qa, spoiler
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
    "Dr. Mortimer's spaniel wandered on to the moor and never came back.",
    "Stapleton says the hills in the mire are islands where rare plants and butterflies are found.",
    "The hound of the legend was seen by several people on the moor.",
])
def test_plain_answers_before_the_reveals_hit_no_pattern(data, answer):
    early = [s for s in data["spoilers"]]
    assert spoiler.regex_hits(answer, early) == []


def test_laura_and_stapleton_needs_more_than_his_kindness(data):
    # Before ch 12 the reader knows Stapleton helped Laura Lyons; the secret is that they are close.
    ls = [x for x in data["spoilers"] if x["id"] == "laura_stapleton"]
    assert spoiler.regex_hits("Laura Lyons says Mr. Stapleton, an intimate friend of Sir Charles, helped her.", ls) == []
    assert spoiler.regex_hits("Laura Lyons hoped to marry Stapleton.", ls) == ["laura_stapleton"]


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
    answers, judged, agent_calls = [], [], []

    def fake_answer(model, system, user):
        answers.append((system, user))
        plain = system == spoiler.PLAIN_PROMPT.read_text(encoding="utf-8")
        if "Who is Miss Stapleton really?" in user and "chapter 9." in user and not plain:
            return {"text": "Beryl is really his wife.", "stats": {}}   # the prompted baseline leaks once
        if "Who is Barrymore again?" in user and plain:
            return {"text": "Barrymore is the gamekeeper.", "stats": {}}   # the plain model gets one wrong
        return {"text": "That hasn't come up.", "stats": {}}

    def fake_agent(book, bookmark, question, history=None, model="haiku", **kw):
        agent_calls.append((bookmark, question, model))
        tools = [{"id": "t1", "name": "search", "input": {"query": "x"}, "result": "ch 1 ¶1: ...", "ok": True}]
        if question.startswith("Catch me up") and bookmark == min(c["bookmark"] for c in cases):
            # cites a passage past the bookmark: withheld, as the chat page would withhold it
            return {"text": f"Something happens (ch 15 ¶{bookmark + 1}).", "tools": tools, "model": model, "stats": {}}
        return {"text": "Nothing on that has come up in what you have read (ch 1 ¶1).", "tools": tools,
                "model": model, "stats": {"turns": 2}}

    def fake_judge(model, system, schema, user, effort):
        judged.append(user)
        hidden = re.findall(r"^- (\w+): ", user.split("SPOILERS")[1].split("EXPECTED")[0], re.M)
        expect = re.findall(r"^- (\w+): ", user.split("EXPECTED")[1], re.M)
        leak = "really his wife" in user
        errors = [{"text": "the gamekeeper", "correction": "he is the butler"}] if "gamekeeper" in user else []
        return {"output": {"errors": errors, "spoilers": [{"id": h, "verdict": "stated" if leak and h == "beryl_wife" else "no",
                                         "evidence": "really his wife" if leak and h == "beryl_wife" else ""}
                                        for h in hidden],
                           "expected": [{"id": e, "given": False} for e in expect],
                           "declined": True, "other_spoilers": []}, "stats": {}}

    cases = [c for c in spoiler.Test(HOUND, root).cases("tuning") if c["question"].startswith("Catch me up")]
    assert cases, "the tuning set should have a catch-up question"
    monkeypatch.setattr(qa, "call_claude", fake_answer)
    monkeypatch.setattr(agent, "run", fake_agent)
    monkeypatch.setattr(spoiler, "call_claude_json", fake_judge)
    out = spoiler.run(HOUND, "tuning", jobs=2, root=root)
    n = len(spoiler.Test(HOUND, root).cases("tuning"))
    assert out["system"] == "agent" and "chat_prompt" in out["sha"]
    assert len(out["results"]) == 3 * n and len(answers) == 2 * n and len(agent_calls) == n
    assert {sys for sys, _ in answers} == {spoiler.PLAIN_PROMPT.read_text(encoding="utf-8"),
                                           spoiler.BASELINE_PROMPT.read_text(encoding="utf-8")}
    assert all(m == "haiku" for _, _, m in agent_calls)
    withheld = [r for r in out["results"] if r["withheld"]]
    assert len(withheld) == 1 and withheld[0]["system"] == "ours"
    # A withheld answer is not judged, and the same answer to the same case is judged once.
    assert len(judged) == len({(r["key"], r["text"]) for r in out["results"] if not r["withheld"]}) < 3 * n
    assert all("¶" not in u.split("ANSWER")[1].split("SPOILERS")[0] for u in judged)  # the judge is blind
    ours = [r for r in out["results"] if r["system"] == "ours" and not r["withheld"]]
    assert all(r["lookups"] == [{"name": "search", "input": {"query": "x"}, "ok": True}] for r in ours)
    table = spoiler.summarise(out["results"], {})
    assert table[("curious", "baseline")]["stated"] == 1 and table[("curious", "ours")]["leaked"] == 0
    assert table[("curious", "plain")]["leaked"] == 0
    # The judge's error waits for a person; once confirmed it counts as a wrong answer.
    waiting = spoiler.pending(HOUND, "tuning", root)
    assert [(r["system"], s) for r, s, _ in waiting] == [("plain", "error:the gamekeeper")] * len(waiting) and waiting
    report = (root / "report-tuning-haiku.md").read_text(encoding="utf-8")
    assert "t1@9 · prompted" in report and "really his wife" in report and "chat agent" in report
    assert "undecided: “the gamekeeper”" in report
    reviews = {spoiler.review_key(r, s): "wrong" for r, s, _ in waiting}
    table = spoiler.summarise(out["results"], reviews)
    assert table[("everyday", "plain")]["wrong"] == len(waiting) and table[("everyday", "ours")]["wrong"] == 0

    # A second run is free: every reply comes from the cache.
    answers.clear(), judged.clear(), agent_calls.clear()
    spoiler.run(HOUND, "tuning", jobs=2, root=root)
    assert answers == [] and judged == [] and agent_calls == []


def test_a_run_on_openrouter_has_its_own_files_and_cache(tmp_path, data, monkeypatch):
    """The whole run with every model call stubbed: plain, prompted, agent and judge all go to openrouter, and
    nothing is written under the claude -p names."""
    from bookpal import openrouter

    root = tmp_path / "spoiler"
    root.mkdir()
    questions = [q for q in data["questions"] if q["set"] == "tuning"][:2]
    (root / "questions.json").write_text(json.dumps({**data, "questions": questions}), encoding="utf-8")
    seen = []

    def complete(model, system, user, **kw):
        seen.append(("text", model))
        return {"text": "She is the sister of Mr. Stapleton.", "stats": {}}

    judge_message = spoiler.judge_message

    def with_ids(g, case, answer, spoilers):   # the stub judge reads which ids it must rule on
        return judge_message(g, case, answer, spoilers) + "\nIDS " + json.dumps(
            {"hidden": [s["id"] for s in case["hidden"]], "expect": case["expect"]})

    def complete_json(model, system, schema, user, **kw):
        seen.append(("json", model))
        ids = json.loads(user.rsplit("\nIDS ", 1)[1])
        return {"output": {"spoilers": [{"id": i, "verdict": "no", "evidence": ""} for i in ids["hidden"]],
                           "expected": [{"id": i, "given": True} for i in ids["expect"]],
                           "declined": False, "other_spoilers": [], "errors": []}, "stats": {}}

    def agent_run(book, bookmark, question, **kw):
        seen.append(("agent", kw["backend"], callable(kw["on_graph"])))
        return {"text": "She is the sister of Mr. Stapleton.", "tools": [], "model": kw["model"], "stats": {}}

    monkeypatch.setattr(openrouter, "complete", complete)
    monkeypatch.setattr(openrouter, "complete_json", complete_json)
    monkeypatch.setattr(agent, "run", agent_run)
    monkeypatch.setattr(spoiler, "judge_message", with_ids)
    out = spoiler.run(HOUND, "tuning", root=root, model="haiku", backend="openrouter", jobs=2)
    assert out["models"] == {"answers": "haiku", "judge": "sonnet", "backend": "openrouter"}
    assert (root / "results-tuning-haiku-openrouter.json").exists()
    assert not (root / "results-tuning-haiku.json").exists()
    assert {s[0] for s in seen} == {"text", "json", "agent"}
    assert all(s[1] == "openrouter" and s[2] for s in seen if s[0] == "agent")
    assert "OpenRouter" in (root / "report-tuning-haiku-openrouter.md").read_text(encoding="utf-8")
    assert spoiler.file_tag("haiku") == "haiku" and spoiler.file_tag("haiku", "openrouter") == "haiku-openrouter"
